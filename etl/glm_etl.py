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

Cada hora procesada queda registrada en la tabla glm_horas. Con la opción
--pendientes N, el ETL revisa las N horas anteriores a la hora actual y
procesa las que no están registradas o quedaron incompletas, por ejemplo
porque la máquina virtual estuvo apagada o los archivos se publicaron tarde.

Ejemplos de ejecución:
    python etl/glm_etl.py --fecha 2026-10-15 --hora 21 --bbox=-82,-4.3,-66.8,13.5
    python etl/glm_etl.py --pendientes 24 --bbox=-82,-4.3,-66.8,13.5
"""

import argparse
import logging
import os
from datetime import date, datetime, timedelta, timezone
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

    p.add_argument(
        "--pendientes",
        type=int,
        metavar="N",
        help=(
            "Procesa las horas no registradas o incompletas entre las N horas "
            "anteriores a la hora actual. Reemplaza a --fecha y --hora."
        )
    )

    a = p.parse_args()

    # Sin --pendientes, la fecha y la hora son obligatorias.
    # El área de consulta es obligatoria en los dos modos.
    obligatorios = ("bbox",) if a.pendientes is not None else ("fecha", "hora", "bbox")

    for nombre in obligatorios:
        if getattr(a, nombre) is None:
            p.error(
                f"Falta el parámetro --{nombre} "
                f"o la variable de entorno GLM_{nombre.upper()}."
            )

    if a.pendientes is not None and not 1 <= a.pendientes <= 168:
        p.error("--pendientes debe estar entre 1 y 168 horas.")

    # Convierte los parámetros al tipo de dato correspondiente.
    try:
        if a.pendientes is None:
            a.fecha = date.fromisoformat(a.fecha)
            a.hora = int(a.hora)
        a.bbox = tuple(float(v) for v in a.bbox.split(","))

    except ValueError as e:
        p.error(f"Parámetro inválido: {e}")

    # Verifica que la hora y las coordenadas estén dentro de los rangos válidos.
    if a.pendientes is None and not 0 <= a.hora <= 23:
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


def registrar_hora(con, inicio, archivos, leidos, filtrados, insertados):
    """Registra la hora procesada en glm_horas, o actualiza su registro si ya existía."""

    with con.cursor() as cur:
        cur.execute(
            "INSERT INTO glm_horas "
            "(hora_utc, archivos, descargas_leidas, descargas_area, "
            "registros_nuevos, completa) "
            "VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (hora_utc) DO UPDATE SET "
            "archivos = EXCLUDED.archivos, "
            "descargas_leidas = EXCLUDED.descargas_leidas, "
            "descargas_area = EXCLUDED.descargas_area, "
            "registros_nuevos = EXCLUDED.registros_nuevos, "
            "completa = EXCLUDED.completa, "
            "procesada_en = now()",
            (
                inicio,
                archivos,
                leidos,
                filtrados,
                insertados,
                archivos >= ARCHIVOS_POR_HORA
            )
        )


def horas_pendientes(con, n):
    """Devuelve las horas, entre las n anteriores a la actual, que no están completas.

    Cada hora va con el número de archivos procesados en su última ejecución,
    o None si nunca se procesó.
    """

    # La hora en curso no se incluye porque sus archivos todavía se están publicando.
    actual = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    candidatas = [actual - timedelta(hours=k) for k in range(n, 0, -1)]

    with con.cursor() as cur:
        cur.execute(
            "SELECT hora_utc, archivos, completa FROM glm_horas WHERE hora_utc >= %s",
            (candidatas[0],)
        )
        registro = {fila[0]: (fila[1], fila[2]) for fila in cur.fetchall()}

    return [
        (h, registro.get(h, (None, False))[0])
        for h in candidatas
        if not registro.get(h, (None, False))[1]
    ]


def archivos_en_bucket(fecha, hora):
    """Cuenta los archivos NetCDF publicados para una hora, sin descargarlos."""

    fs = s3fs.S3FileSystem(anon=True)
    prefijo = f"{BUCKET}/{fecha.year}/{fecha.timetuple().tm_yday:03d}/{hora:02d}"

    try:
        return sum(1 for r in fs.ls(prefijo) if r.endswith(".nc"))
    except FileNotFoundError:
        return 0


def procesar_hora(con, fecha, hora, a):
    """Extrae, transforma y carga una hora, y la registra en glm_horas."""

    log.info(
        "Inicio del procesamiento | Fecha: %s | Hora: %02d UTC | Área: %s",
        fecha,
        hora,
        a.bbox
    )

    # Descarga los archivos correspondientes al periodo seleccionado.
    archivos = extraer(fecha, hora, a.carpeta)

    # Lleva el registro de las descargas leídas, seleccionadas e insertadas.
    leidos = filtrados = insertados = 0

    # Procesa los archivos uno por uno para limitar el uso de memoria.
    for ruta in archivos:

        n, filas = transformar(ruta, a.bbox)

        leidos += n
        filtrados += len(filas)
        insertados += cargar(con, filas)

    # Las descargas y el registro de la hora se confirman en una sola
    # transacción. Si ocurre un error antes, no queda nada de esta hora.
    inicio = datetime(fecha.year, fecha.month, fecha.day, hora, tzinfo=timezone.utc)
    registrar_hora(con, inicio, len(archivos), leidos, filtrados, insertados)
    con.commit()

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


def main():
    """Ejecuta la extracción, transformación y carga de las descargas eléctricas."""

    # Registra la fecha, la hora y el estado de cada etapa del proceso.
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s"
    )

    a = argumentos()

    con = psycopg2.connect()

    try:
        # Ejecuta el script SQL que prepara las tablas de destino.
        with con.cursor() as cur:
            cur.execute(SQL_TABLA.read_text(encoding="utf-8"))
        con.commit()

        if a.pendientes is None:
            procesar_hora(con, a.fecha, a.hora, a)
            return

        horas = horas_pendientes(con, a.pendientes)
        log.info(
            "Horas pendientes entre las %d anteriores: %d",
            a.pendientes,
            len(horas)
        )

        # Cada hora se confirma por separado: si una falla,
        # las anteriores quedan guardadas y registradas.
        for h, procesados in horas:

            # Una hora incompleta solo se procesa de nuevo si la NOAA publicó
            # archivos nuevos. Si no, se evita descargar otra vez la misma hora.
            if procesados is not None:
                publicados = archivos_en_bucket(h.date(), h.hour)
                if publicados <= procesados:
                    log.info(
                        "Hora %s incompleta (%d archivos) y sin archivos nuevos "
                        "en el bucket. Se omite.",
                        f"{h:%Y-%m-%d %H} UTC",
                        procesados
                    )
                    continue

            try:
                procesar_hora(con, h.date(), h.hour, a)

            except FileNotFoundError as e:
                log.warning("%s. La hora queda pendiente.", e)

    finally:
        # Cerrar sin confirmar revierte la hora que estaba en proceso.
        con.close()


if __name__ == "__main__":
    main()
