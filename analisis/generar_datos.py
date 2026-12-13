"""Prepara los datos de entrada para el análisis espacial de la Parte 3.

Los datos se almacenan en el archivo analisis/entrada.gpkg, con tres capas en el
sistema de referencia WGS 84 (EPSG:4326):

- area_estudio: área de 1° de longitud por 1° de latitud en la Orinoquía colombiana.
- geometrias_referencia: 10 geometrías reales de OpenStreetMap, elegidas al azar
  entre las vías, los ríos, las líneas de transmisión eléctrica y las áreas
  protegidas del área de estudio. Combinan líneas, multilíneas y polígonos.
- focos_calor: 1.000 puntos generados al azar dentro del área, cada uno con un
  identificador y una fecha. No corresponden a incendios reales.

Las geometrías candidatas se descargan una sola vez de la API Overpass de
OpenStreetMap y se guardan en analisis/osm_area.geojson. Las ejecuciones siguientes
leen ese archivo, de modo que el resultado no cambia aunque OpenStreetMap se
actualice. Se utiliza una semilla fija para que la selección de geometrías y la
generación de focos se repitan igual en cada ejecución.

Datos de OpenStreetMap © colaboradores de OpenStreetMap, licencia ODbL.

Uso: python analisis/generar_datos.py
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import linemerge, unary_union

# Parámetros del área de estudio y de los focos de calor.
SEMILLA = 2026
LON_MIN, LON_MAX = -72.5, -71.5
LAT_MIN, LAT_MAX = 4.0, 5.0
N_FOCOS = 1000

# Periodo seleccionado para simular los focos de calor durante la temporada seca.
FECHA_INICIO = date(2026, 1, 1)
FECHA_FIN = date(2026, 3, 31)

# Número de geometrías que se eligen de cada tipo (10 en total).
CUOTA = {"vía": 3, "río": 3, "red eléctrica": 1, "área protegida": 3}

# Criterios para que una geometría sea candidata:
# - vías de al menos 5 km, para excluir las calles urbanas cortas;
# - áreas protegidas de al menos 500 ha, para que se vean en el mapa a escala 1:650.000;
# - se excluyen las madreviejas, que son brazos abandonados de un río y no un río distinto.
VIA_MIN_KM = 5
AREA_MIN_HA = 500

CARPETA = Path(__file__).resolve().parent
SALIDA = CARPETA / "entrada.gpkg"
CANDIDATAS = CARPETA / "osm_area.geojson"
OVERPASS = "https://overpass-api.de/api/interpreter"

# Consulta a OpenStreetMap: vías principales, ríos, líneas de transmisión y áreas protegidas.
BBOX = f"({LAT_MIN},{LON_MIN},{LAT_MAX},{LON_MAX})"
CONSULTA = (
    "[out:json][timeout:120];("
    f'way["highway"~"^(trunk|primary|secondary|tertiary)$"]{BBOX};'
    f'way["waterway"="river"]{BBOX};'
    f'way["power"="line"]{BBOX};'
    f'way["boundary"="protected_area"]{BBOX};'
    ");out tags geom;"
)


def descargar_candidatas(area):
    """Descarga las geometrías de OpenStreetMap y las agrupa por tipo y nombre."""
    datos = urllib.parse.urlencode({"data": CONSULTA}).encode()
    pedido = urllib.request.Request(OVERPASS, data=datos, headers={"User-Agent": "prueba-geo-analisis/1.0"})

    # Si el servidor devuelve un error HTTP (el público de Overpass suele responder 502 o 504),
    # espera 30 segundos y repite la solicitud. Son tres intentos en total.
    for intento in range(3):
        try:
            with urllib.request.urlopen(pedido, timeout=180) as r:
                elementos = json.load(r)["elements"]
            break
        except urllib.error.HTTPError as error:
            if intento == 2:
                raise
            print(f"Overpass respondió {error.code}; se reintenta en 30 s")
            time.sleep(30)

    partes = {}
    for e in elementos:
        t = e.get("tags", {})
        coords = [(p["lon"], p["lat"]) for p in e.get("geometry", [])]
        if len(coords) < 2:
            continue
        if "highway" in t:
            tipo, nombre = "vía", t.get("name") or t.get("ref")
        elif t.get("waterway") == "river":
            tipo, nombre = "río", t.get("name")
        elif t.get("power") == "line":
            # Las líneas de transmisión no tienen nombre en OpenStreetMap; se agrupan por tensión,
            # de modo que una geometría puede reunir varios tramos y líneas de la misma tensión.
            kv = int(t["voltage"].split(";")[0]) // 1000 if t.get("voltage") else None
            tipo, nombre = "red eléctrica", f"Línea de transmisión {kv} kV" if kv else None
        elif t.get("protect_class") == "5" and coords[0] == coords[-1] and len(coords) >= 4:
            # Áreas protegidas con protect_class=5 que forman un polígono cerrado. En esta zona
            # todas son reservas naturales de la sociedad civil, áreas protegidas del SINAP.
            tipo, nombre = "área protegida", t.get("name")
        else:
            continue
        if not nombre:
            continue
        geom = Polygon(coords) if tipo == "área protegida" else LineString(coords)
        partes.setdefault((tipo, nombre), []).append(geom)

    # Une los tramos de cada elemento y los recorta al área de estudio.
    filas = []
    for (tipo, nombre), geoms in sorted(partes.items()):
        unido = unary_union(geoms) if tipo == "área protegida" else linemerge(geoms)
        recortado = unido.intersection(area)
        if not recortado.is_empty:
            filas.append({"tipo": tipo, "nombre": nombre, "geometry": recortado})
    candidatas = gpd.GeoDataFrame(filas, crs="EPSG:4326")
    candidatas.to_file(CANDIDATAS, driver="GeoJSON")
    return candidatas


def elegir_geometrias(candidatas, rng):
    """Elige al azar, con la semilla, el número de geometrías definido para cada tipo."""
    # Longitudes y áreas se miden en EPSG:9377, en metros.
    metrico = candidatas.to_crs(9377)
    tipo = candidatas["tipo"]
    validas = candidatas[
        ((tipo != "vía") | (metrico.length / 1000 >= VIA_MIN_KM))
        & ((tipo != "área protegida") | (metrico.area / 10_000 >= AREA_MIN_HA))
        & ~candidatas["nombre"].str.contains("Madrevieja")
    ]

    # Las candidatas se ordenan por nombre para que la misma semilla elija siempre las mismas,
    # sin importar el orden en que las devuelva Overpass. Se eligen sin repetir.
    elegidas = []
    for tipo, n in CUOTA.items():
        grupo = validas[validas["tipo"] == tipo].sort_values("nombre")
        elegidas.append(grupo.iloc[np.sort(rng.choice(len(grupo), size=n, replace=False))])
    geometrias = gpd.GeoDataFrame(
        pd.concat(elegidas, ignore_index=True), crs="EPSG:4326")
    geometrias.insert(0, "id", range(1, len(geometrias) + 1))
    return geometrias[["id", "tipo", "nombre", "geometry"]]


def main():
    """Prepara las tres capas, verifica las geometrías y guarda los resultados."""

    # Delimita el área de estudio a partir de las coordenadas definidas.
    area = box(LON_MIN, LAT_MIN, LON_MAX, LAT_MAX)

    # Usa las candidatas guardadas; solo descarga de OpenStreetMap si no existen.
    if CANDIDATAS.exists():
        candidatas = gpd.read_file(CANDIDATAS)
    else:
        print("Descargando geometrías de OpenStreetMap...")
        candidatas = descargar_candidatas(area)

    # Generadores aleatorios independientes: cambiar la selección de geometrías
    # no altera la ubicación ni las fechas de los focos.
    rng_geom, rng_focos = (np.random.default_rng(s) for s in np.random.SeedSequence(SEMILLA).spawn(2))
    geometrias = elegir_geometrias(candidatas, rng_geom)

    # Distribuye los focos de calor aleatoriamente dentro del área de estudio
    # y asigna a cada uno una fecha del periodo seleccionado.
    dias = (FECHA_FIN - FECHA_INICIO).days
    focos = gpd.GeoDataFrame(
        {
            "id": range(1, N_FOCOS + 1),
            "fecha": [
                FECHA_INICIO + timedelta(days=int(d))
                for d in rng_focos.integers(0, dias + 1, N_FOCOS)
            ],
        },
        geometry=[
            Point(x, y)
            for x, y in zip(
                rng_focos.uniform(LON_MIN, LON_MAX, N_FOCOS),
                rng_focos.uniform(LAT_MIN, LAT_MAX, N_FOCOS)
            )
        ],
        crs="EPSG:4326",
    )

    # Comprueba que las geometrías sean válidas, que todos los elementos se
    # encuentren dentro del área de estudio y que se combinen los tres tipos de geometría.
    tipos_geom = set(geometrias.geom_type)
    assert geometrias.covered_by(area).all(), "Hay geometrías fuera del área de estudio"
    assert geometrias.is_valid.all(), "Hay geometrías inválidas"
    assert focos.within(area).all(), "Hay focos fuera del área de estudio"
    assert {"LineString", "MultiLineString"} <= tipos_geom and tipos_geom & {"Polygon", "MultiPolygon"}, \
        f"Las geometrías no combinan líneas, multilíneas y polígonos: {tipos_geom}"

    # Reemplaza el archivo anterior y guarda las tres capas en un GeoPackage.
    SALIDA.unlink(missing_ok=True)
    gpd.GeoDataFrame(
        {"nombre": ["Área de estudio, Orinoquía"]},
        geometry=[area],
        crs="EPSG:4326"
    ).to_file(SALIDA, layer="area_estudio", driver="GPKG")

    geometrias.to_file(SALIDA, layer="geometrias_referencia", driver="GPKG")
    focos.to_file(SALIDA, layer="focos_calor", driver="GPKG")

    # Muestra un resumen de los datos preparados.
    print(f"Archivo guardado en {SALIDA}")
    print("Geometrías de referencia elegidas:")
    print(geometrias.assign(geom=geometrias.geom_type)[["id", "tipo", "nombre", "geom"]].to_string(index=False))
    print(f"Focos de calor generados: {len(focos)}")
    print(f"Periodo: del {focos.fecha.min()} al {focos.fecha.max()}")


if __name__ == "__main__":
    main()
