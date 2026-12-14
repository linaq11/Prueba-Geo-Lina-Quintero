"""
Mapa interactivo en 3D de las descargas eléctricas GLM de una hora.

Agrupa las descargas en hexágonos de igual tamaño, calculados en EPSG:9377,
y escribe una página HTML en la que cada hexágono es una columna cuya altura
y color dependen del número de descargas. La página usa deck.gl y MapLibre
desde un CDN y el mapa base oscuro de CARTO, sin llaves de acceso.

Lee los datos igual que etl/mapa_rayos.py: de la tabla glm_flashes, o de una
exportación en CSV con --csv.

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
from mapa_rayos import leer_flashes  # noqa: E402

SQRT3 = math.sqrt(3)


def argumentos():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    p.add_argument("--fecha", required=True, help="Fecha UTC, AAAA-MM-DD")
    p.add_argument("--hora", required=True, type=int, help="Hora UTC, 0 a 23")
    p.add_argument("--csv", help="Exportación de glm_flashes, en vez de la base")
    p.add_argument("--lado-km", type=float, default=10,
                   help="Distancia del centro a cada vértice del hexágono, en km")
    p.add_argument("--bbox", default="-82,-4.3,-66.8,13.5",
                   help="Área de consulta del ETL (oeste,sur,este,norte), solo para el texto del panel")
    p.add_argument("--limites", default=CARPETA / "limites.gpkg")
    p.add_argument("--salida", default=CARPETA / "mapa_rayos_3d.html")
    return p.parse_args()


def hexagonos(x, y, lado):
    """Asigna cada punto a un hexágono con vértice hacia arriba.

    Usa coordenadas axiales y el redondeo cúbico. Devuelve los centros de los
    hexágonos ocupados y el número de puntos de cada uno.
    """

    q = (SQRT3 / 3 * x - y / 3) / lado
    r = (2 / 3 * y) / lado
    s = -q - r

    rq, rr, rs = np.round(q), np.round(r), np.round(s)
    dq, dr, ds = np.abs(rq - q), np.abs(rr - r), np.abs(rs - s)
    corrige_q = (dq > dr) & (dq > ds)
    corrige_r = ~corrige_q & (dr > ds)
    rq = np.where(corrige_q, -rr - rs, rq)
    rr = np.where(corrige_r, -rq - rs, rr)

    celdas, conteo = np.unique(np.column_stack([rq, rr]), axis=0, return_counts=True)
    cx = lado * SQRT3 * (celdas[:, 0] + celdas[:, 1] / 2)
    cy = lado * 1.5 * celdas[:, 1]
    return cx, cy, conteo


def main():
    a = argumentos()
    d, inicio = leer_flashes(a)

    a_9377 = Transformer.from_crs(4326, 9377, always_xy=True)
    a_4326 = Transformer.from_crs(9377, 4326, always_xy=True)
    x, y = a_9377.transform(d["lon"].to_numpy(), d["lat"].to_numpy())

    lado = a.lado_km * 1000
    cx, cy, conteo = hexagonos(x, y, lado)
    lon, lat = a_4326.transform(cx, cy)

    # Cada descarga cae en un solo hexágono.
    if int(conteo.sum()) != len(d):
        raise SystemExit(f"Los hexágonos suman {conteo.sum()} y hay {len(d)} descargas")

    # El ETL filtra por el bounding box nacional, que también cubre países vecinos y mar.
    # Se cuentan aparte las descargas sobre el territorio continental e insular, con la unión
    # de los departamentos de Natural Earth 1:10 millones (incluye San Andrés y Providencia).
    deptos = gpd.read_file(a.limites, layer="departamentos")
    puntos = gpd.GeoSeries(gpd.points_from_xy(d["lon"], d["lat"]), crs=4326)
    nacional = int(puntos.within(deptos.to_crs(4326).geometry.union_all()).sum())

    orden = np.argsort(conteo)
    celdas = [[round(float(lon[i]), 4), round(float(lat[i]), 4), int(conteo[i])]
              for i in orden]

    hora_col = (inicio.hour - 5) % 24
    datos = {
        "celdas": celdas,
        "lado_m": lado,
        "total": int(len(d)),
        "nacional": nacional,
        "bbox": [float(v) for v in a.bbox.split(",")],
        "maximo": int(conteo.max()),
        "fecha": inicio.strftime("%d/%m/%Y"),
        "hora": f"{inicio.hour:02d}:00 a {(inicio.hour + 1) % 24:02d}:00 UTC "
                f"({hora_col:02d}:00 a {(hora_col + 1) % 24:02d}:00 hora de Colombia)",
    }

    plantilla = (CARPETA / "mapa_rayos_3d.plantilla.html").read_text(encoding="utf-8")
    html = plantilla.replace("/*DATOS*/null", json.dumps(datos, ensure_ascii=False))
    Path(a.salida).write_text(html, encoding="utf-8")

    print(f"Descargas: {len(d)} | hexágonos ocupados: {len(celdas)} | "
          f"máximo en un hexágono: {conteo.max()}")
    print(f"Sobre el territorio de Colombia: {nacional} ({nacional / len(d):.1%})")
    print(f"Mapa: {a.salida}")


if __name__ == "__main__":
    main()
