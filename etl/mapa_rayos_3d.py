"""
Genera un mapa interactivo en 3D de las descargas eléctricas detectadas
por el sensor GLM del satélite GOES-19 durante una hora.

Las descargas se agrupan en hexágonos de igual tamaño, construidos en el
sistema de referencia MAGNA-SIRGAS 2018 / Origen Nacional (EPSG:9377).
La altura y el color de cada hexágono representan la cantidad de descargas
registradas en su interior.

Además, se calcula cuántas descargas se encuentran dentro del territorio
continental e insular de Colombia, a partir de los límites departamentales
de Natural Earth.

Los datos se leen igual que en etl/mapa_rayos.py: se consultan en la tabla
glm_flashes de PostgreSQL o se leen desde un archivo CSV mediante la
opción --csv.

El mapa se genera en formato HTML y utiliza las bibliotecas deck.gl y
MapLibre, junto con el mapa base de CARTO, sin llaves de acceso. Se necesita
conexión a internet para visualizarlo.

Uso:
    python etl/mapa_rayos_3d.py --fecha 2026-10-05 --hora 20
    python etl/mapa_rayos_3d.py --fecha 2026-10-05 --hora 20 --csv glm.csv
"""

import argparse
import json
import math
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
from pyproj import Transformer

CARPETA = Path(__file__).resolve().parent
sys.path.insert(0, str(CARPETA))
from mapa_rayos import BBOX, hora_colombia, leer_flashes  # noqa: E402

SQRT3 = math.sqrt(3)


def positivo(valor):
    """Comprueba que el tamaño del hexágono sea mayor que cero."""

    v = float(valor)
    if v <= 0:
        raise argparse.ArgumentTypeError("debe ser mayor que cero")
    return v


def argumentos():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    p.add_argument("--fecha", required=True, help="Fecha UTC, AAAA-MM-DD")
    p.add_argument("--hora", required=True, type=int, choices=range(24), metavar="HORA",
                   help="Hora UTC, 0 a 23")
    p.add_argument("--csv", help="Exportación de glm_flashes, en vez de la base")
    p.add_argument("--lado-km", type=positivo, default=10,
                   help="Distancia del centro a cada vértice del hexágono, en km")
    p.add_argument("--bbox", default=BBOX,
                   help="Área de consulta del ETL: oeste,sur,este,norte (GLM_BBOX). "
                        "Solo se usa en el texto del panel")
    p.add_argument("--limites", default=CARPETA / "limites.gpkg")
    p.add_argument("--salida", default=CARPETA / "mapa_rayos_3d.html")
    return p.parse_args()


def hexagonos(x, y, lado):
    """Agrupa las descargas eléctricas en una malla de hexágonos regulares
    con un vértice hacia arriba.

    Cada descarga se asigna a un único hexágono según su ubicación. La función
    devuelve las coordenadas del centro de los hexágonos que contienen
    descargas y la cantidad registrada en cada uno.
    """

    # Convierte las coordenadas en metros a coordenadas de la malla (q, r, s),
    # que indican la posición de cada punto respecto a los hexágonos.
    q = (SQRT3 / 3 * x - y / 3) / lado
    r = (2 / 3 * y) / lado
    s = -q - r

    # Redondea cada coordenada al entero más cercano. Por separado, este
    # redondeo puede dar una combinación que no corresponde a ningún hexágono.
    rq, rr, rs = np.round(q), np.round(r), np.round(s)

    # Calcula cuánto cambió cada coordenada al redondearla.
    dq, dr, ds = np.abs(rq - q), np.abs(rr - r), np.abs(rs - s)

    # Corrige la coordenada con mayor diferencia para conservar
    # la relación q + r + s = 0, propia de la malla hexagonal.
    corrige_q = (dq > dr) & (dq > ds)
    corrige_r = ~corrige_q & (dr > ds)
    rq = np.where(corrige_q, -rr - rs, rq)
    rr = np.where(corrige_r, -rq - rs, rr)

    # Identifica los hexágonos ocupados y cuenta las descargas en cada uno.
    celdas, conteo = np.unique(np.column_stack([rq, rr]), axis=0, return_counts=True)

    # Calcula las coordenadas del centro de cada hexágono en metros.
    cx = lado * SQRT3 * (celdas[:, 0] + celdas[:, 1] / 2)
    cy = lado * 1.5 * celdas[:, 1]
    return cx, cy, conteo


def main():
    a = argumentos()
    d, inicio = leer_flashes(a)

    # Transforma las coordenadas geográficas a EPSG:9377 para construir
    # hexágonos cuyas dimensiones se expresan en metros.
    a_9377 = Transformer.from_crs(4326, 9377, always_xy=True)
    a_4326 = Transformer.from_crs(9377, 4326, always_xy=True)
    x, y = a_9377.transform(d["lon"].to_numpy(), d["lat"].to_numpy())

    # Convierte el tamaño de los hexágonos de kilómetros a metros
    # y agrupa las descargas según su ubicación.
    lado = a.lado_km * 1000
    cx, cy, conteo = hexagonos(x, y, lado)

    # Transforma los centros de los hexágonos a coordenadas geográficas
    # para representarlos en el mapa interactivo.
    lon, lat = a_4326.transform(cx, cy)

    # Comprueba que el número total de descargas se conserve
    # después de agruparlas en hexágonos.
    if int(conteo.sum()) != len(d):
        raise SystemExit(f"Los hexágonos suman {conteo.sum()} y hay {len(d)} descargas")

    # El área de consulta incluye Colombia, parte de los países vecinos
    # y zonas marítimas. Para estimar cuántas descargas se registraron
    # sobre el territorio continental e insular de Colombia, se unen los
    # límites departamentales de Natural Earth, a escala 1:10.000.000,
    # que incluyen San Andrés y Providencia. Por esa escala, el conteo es
    # aproximado cerca de las fronteras y de la costa.
    deptos = gpd.read_file(a.limites, layer="departamentos")
    puntos = gpd.GeoSeries(gpd.points_from_xy(d["lon"], d["lat"]), crs=4326)
    nacional = int(puntos.within(deptos.to_crs(4326).geometry.union_all()).sum())

    # Ordena los hexágonos de menor a mayor número de descargas
    # y prepara las coordenadas para el mapa interactivo.
    orden = np.argsort(conteo)
    celdas = [[round(float(lon[i]), 4), round(float(lat[i]), 4), int(conteo[i])]
              for i in orden]

    # Reúne los datos que se mostrarán en el mapa y en el panel informativo.
    datos = {
        "celdas": celdas,
        "lado_m": lado,
        "total": int(len(d)),
        "nacional": nacional,
        "bbox": [float(v) for v in a.bbox.split(",")],
        "maximo": int(conteo.max()),
        "fecha": inicio.strftime("%d/%m/%Y"),
        "hora": f"{inicio.hour:02d}:00 a {(inicio.hour + 1) % 24:02d}:00 UTC "
                f"({hora_colombia(inicio)})",
    }

    # Incorpora los resultados en la plantilla HTML y guarda el mapa.
    plantilla = (CARPETA / "mapa_rayos_3d.plantilla.html").read_text(encoding="utf-8")
    html = plantilla.replace("/*DATOS*/null", json.dumps(datos, ensure_ascii=False))
    Path(a.salida).write_text(html, encoding="utf-8")

    print(f"Descargas: {len(d)} | hexágonos ocupados: {len(celdas)} | "
          f"máximo en un hexágono: {conteo.max()}")
    print(f"Sobre el territorio de Colombia: {nacional} ({nacional / len(d):.1%})")
    print(f"Mapa: {a.salida}")


if __name__ == "__main__":
    main()
