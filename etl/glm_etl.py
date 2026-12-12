"""Extrae, transforma y carga en PostGIS los datos de descargas eléctricas
detectadas por el sensor GLM del satélite GOES-19.

El proceso se desarrolla en tres etapas:

1. Extracción. Descarga los archivos GLM-L2-LCFA correspondientes a la fecha
   y hora seleccionadas desde el almacenamiento público de la NOAA en AWS.
   La descarga no requiere una cuenta de AWS.

2. Transformación. Lee los archivos NetCDF con xarray y selecciona las
   descargas eléctricas ubicadas dentro del área de consulta. Para cada
   descarga obtiene su ubicación, energía, área, indicador de calidad
   y fecha y hora del primer evento en tiempo universal coordinado (UTC).

3. Carga. Almacena los registros en la tabla glm_flashes de PostGIS.
   Si se procesa nuevamente un archivo, se omiten los registros que
   ya existen en la base de datos.

La fecha, la hora y los límites del área de consulta se pueden indicar
al ejecutar el script o mediante las variables de entorno GLM_FECHA,
GLM_HORA y GLM_BBOX. Los valores indicados en el comando tienen prioridad.

La conexión a PostgreSQL utiliza las variables de entorno PGHOST, PGPORT,
PGDATABASE, PGUSER y PGPASSWORD.

Ejemplo de ejecución:
    python etl/glm_etl.py --fecha 2026-10-15 --hora 21 --bbox=-82,-4.3,-66.8,13.5
"""

import argparse
import logging
import os
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import psycopg2
import s3fs
import xarray as xr
from psycopg2.extras import execute_values

# Ubicación de los archivos del sensor GLM en el almacenamiento público de AWS.
BUCKET = "noaa-goes19/GLM-L2-LCFA"

# Cada archivo contiene 20 segundos de observaciones.
ARCHIVOS_POR_HORA = 180

# Script SQL que prepara la tabla de descargas eléctricas en PostGIS.
SQL_TABLA = Path(__file__).resolve().parent.parent / "sql" / "03_glm.sql"

log = logging.getLogger("glm_etl")


def argumentos():
    """Lee y valida la fecha, la hora y los límites del área de consulta."""

    p = argparse.ArgumentParser(
        description=(
            "Descarga y almacena en PostGIS los datos de descargas "
            "eléctricas del sensor GLM del satélite GOES-19."
        )
    )

    # Los parámetros se pueden definir desde la terminal
    # o mediante variables de entorno.
    p.add_argument(
        "--fecha",
        default=os.environ.get("GLM_FECHA") or None,
        help="Fecha en UTC con formato AAAA-MM-DD (GLM_FECHA)."
    )

    p.add_argument(
        "--hora",
        default=os.environ.get("GLM_HORA") or None,
        help="Hora en UTC, entre 0 y 23 (GLM_HORA)."
    )

    p.add_argument(
        "--bbox",
        default=os.environ.get("GLM_BBOX") or None,
        help="Límites del área en grados, en el orden oeste,sur,este,norte (GLM_BBOX)."
    )

    p.add_argument(
        "--carpeta",
        default=os.environ.get("GLM_DIR") or "datos_glm",
        help="Carpeta de descarga (GLM_DIR). Por defecto se utiliza datos_glm."
    )

    p.add_argument(
        "--borrar",
        action="store_true",
        help="Elimina los archivos NetCDF procesados al finalizar la carga."
    )

    a = p.parse_args()

    # Comprueba que se hayan definido los tres parámetros obligatorios.
    for nombre in ("fecha", "hora", "bbox"):
        if getattr(a, nombre) is None:
            p.error(
                f"Falta el parámetro --{nombre} "
                f"o la variable de entorno GLM_{nombre.upper()}."
            )

    # Convierte los parámetros al tipo de dato correspondiente.
    try:
        a.fecha = date.fromisoformat(a.fecha)
        a.hora = int(a.hora)
        a.bbox = tuple(float(v) for v in a.bbox.split(","))

    except ValueError as e:
        p.error(f"Parámetro inválido: {e}")

    # Verifica que la hora y las coordenadas estén dentro de los rangos válidos.
    if not 0 <= a.hora <= 23:
        p.error("La hora debe estar entre 0 y 23.")

    if len(a.bbox) != 4:
        p.error(
            "El área de consulta debe incluir cuatro coordenadas "
            "en el orden oeste, sur, este y norte."
        )

    oeste, sur, este, norte = a.bbox

    if not (-180 <= oeste < este <= 180 and -90 <= sur < norte <= 90):
        p.error(
            "Las coordenadas están fuera del rango permitido "
            "o los límites del área están invertidos."
        )

    return a


def extraer(fecha, hora, carpeta):
    """Descarga los archivos disponibles para la fecha y hora seleccionadas."""

    # Accede a los datos públicos de la NOAA sin utilizar credenciales de AWS.
    fs = s3fs.S3FileSystem(anon=True)

    # Los archivos se organizan por año, número de día del año y hora UTC.
    dia_juliano = fecha.timetuple().tm_yday

    prefijo = (
        f"{BUCKET}/{fecha.year}/{dia_juliano:03d}/{hora:02d}"
    )

    # Consulta los archivos disponibles y selecciona únicamente los de formato NetCDF.
    remotos = sorted(
        fs.ls(prefijo, detail=True),
        key=lambda x: x["name"]
    )

    remotos = [
        r for r in remotos
        if r["name"].endswith(".nc")
    ]

    if not remotos:
        raise FileNotFoundError(
            f"No se encontraron archivos en s3://{prefijo}"
        )

    # Una hora completa contiene 180 archivos.
    # Si hay menos, se informa al usuario y se procesan los disponibles.
    if len(remotos) < ARCHIVOS_POR_HORA:
        log.warning(
            "Se encontraron %d de los %d archivos esperados. "
            "La información de esta hora puede estar incompleta "
            "o todavía en proceso de publicación.",
            len(remotos),
            ARCHIVOS_POR_HORA
        )

    # Organiza los archivos descargados en carpetas por fecha y hora.
    destino = Path(carpeta) / f"{fecha:%Y%m%d}" / f"{hora:02d}"
    destino.mkdir(parents=True, exist_ok=True)

    locales = [
        destino / Path(r["name"]).name
        for r in remotos
    ]

    # Reutiliza los archivos locales que tienen el mismo tamaño que los originales.
    # Si una descarga quedó incompleta, el archivo se descarga nuevamente.
    faltan = [
        (r["name"], str(l))
        for r, l in zip(remotos, locales)
        if not (l.exists() and l.stat().st_size == r["size"])
    ]

    if faltan:
        log.info(
            "Descargando %d archivos desde s3://%s",
            len(faltan),
            prefijo
        )

        fs.get(
            [r for r, _ in faltan],
            [l for _, l in faltan]
        )

    log.info(
        "Archivos disponibles: %d | Descargados en esta ejecución: %d",
        len(locales),
        len(faltan)
    )

    return locales


def a_utc(t):
    """Convierte la fecha y hora de NumPy al formato de Python con zona horaria UTC."""

    return (
        t.astype("datetime64[us]")
        .astype(datetime)
        .replace(tzinfo=timezone.utc)
    )


def nulo_si_nan(v):
    """Convierte los valores faltantes en registros nulos para PostgreSQL."""

    return None if np.isnan(v) else float(v)


def transformar(ruta, bbox):
    """Lee un archivo NetCDF y selecciona las descargas dentro del área de consulta.

    Devuelve el número total de descargas leídas y los registros seleccionados
    para su almacenamiento en PostGIS.
    """

    oeste, sur, este, norte = bbox

    with xr.open_dataset(ruta) as ds:

        # Algunos archivos pueden no contener descargas eléctricas.
        if ds.sizes.get("number_of_flashes", 0) == 0:
            return 0, []

        # Obtiene las coordenadas de cada descarga.
        lat = ds["flash_lat"].values
        lon = ds["flash_lon"].values

        # Selecciona los puntos ubicados dentro del área de consulta,
        # incluidos aquellos que coinciden con sus límites.
        dentro = (
            (lon >= oeste)
            & (lon <= este)
            & (lat >= sur)
            & (lat <= norte)
        )

        # xarray interpreta los factores de escala, los desplazamientos
        # y los valores faltantes definidos en los metadatos del archivo.
        ids = ds["flash_id"].values[dentro]
        horas = ds["flash_time_offset_of_first_event"].values[dentro]
        energia = ds["flash_energy"].values[dentro]
        area = ds["flash_area"].values[dentro]
        calidad = ds["flash_quality_flag"].values[dentro]

        leidos = lat.size

    lon, lat = lon[dentro], lat[dentro]

    # Organiza los atributos de cada descarga en el orden requerido
    # para su inserción en la base de datos.
    filas = [
        (
            ruta.name,
            int(ids[i]),
            a_utc(horas[i]),
            nulo_si_nan(energia[i]),
            nulo_si_nan(area[i]),
            None if np.isnan(calidad[i]) else int(calidad[i]),
            float(lon[i]),
            float(lat[i])
        )
        for i in range(ids.size)
    ]

    return leidos, filas


def cargar(con, filas):
    """Almacena las descargas en PostGIS y devuelve el número de registros nuevos."""

    if not filas:
        return 0

    with con.cursor() as cur:

        # Inserta los registros en grupos de hasta 1.000 filas.
        # ST_MakePoint crea la geometría a partir de la longitud y la latitud.
        # ST_SetSRID identifica las coordenadas como WGS 84 (EPSG:4326).
        # ON CONFLICT DO NOTHING omite los registros que ya existen.
        nuevas = execute_values(
            cur,
            "INSERT INTO glm_flashes "
            "(archivo, flash_id, fecha_hora, energia_j, area_m2, calidad, geom) "
            "VALUES %s "
            "ON CONFLICT DO NOTHING "
            "RETURNING 1",
            filas,
            template=(
                "(%s, %s, %s, %s, %s, %s, "
                "ST_SetSRID(ST_MakePoint(%s, %s), 4326))"
            ),
            page_size=1000,
            fetch=True,
        )

    return len(nuevas)


def main():
    """Ejecuta la extracción, transformación y carga de las descargas eléctricas."""

    # Registra la fecha, la hora y el estado de cada etapa del proceso.
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s"
    )

    a = argumentos()

    log.info(
        "Inicio del procesamiento | Fecha: %s | Hora: %02d UTC | Área: %s",
        a.fecha,
        a.hora,
        a.bbox
    )

    # Descarga los archivos correspondientes al periodo seleccionado.
    archivos = extraer(a.fecha, a.hora, a.carpeta)

    # Lleva el registro de las descargas leídas, seleccionadas e insertadas.
    leidos = filtrados = insertados = 0

    # Agrupa las operaciones de la base de datos en una sola transacción.
    # Si ocurre un error durante la carga, se revierten los cambios.
    with psycopg2.connect() as con:

        # Ejecuta el script SQL que prepara la tabla de destino.
        with con.cursor() as cur:
            cur.execute(SQL_TABLA.read_text(encoding="utf-8"))

        # Procesa los archivos uno por uno para limitar el uso de memoria.
        for ruta in archivos:

            n, filas = transformar(ruta, a.bbox)

            leidos += n
            filtrados += len(filas)
            insertados += cargar(con, filas)

    con.close()

    # Muestra un resumen de los resultados del proceso.
    log.info(
        "Archivos procesados: %d | Descargas leídas: %d | "
        "Dentro del área de consulta: %d | Registros nuevos: %d",
        len(archivos),
        leidos,
        filtrados,
        insertados
    )

    # Si se utiliza la opción --borrar, elimina los archivos NetCDF
    # procesados una vez finalizada la carga en PostGIS.
    if a.borrar:

        for ruta in archivos:
            ruta.unlink(missing_ok=True)

        log.info("Archivos NetCDF procesados eliminados.")


if __name__ == "__main__":
    main()
