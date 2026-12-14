"""
Genera un mapa de las descargas eléctricas detectadas por el sensor GLM
del satélite GOES-19 durante una hora.

El mapa incluye tres representaciones:

- La distribución espacial de las descargas eléctricas en el área de consulta,
  agrupadas en hexágonos según la cantidad de registros.
- Un acercamiento a Bogotá con áreas de influencia de 5 y 10 km alrededor
  de la Plaza de Bolívar.
- Un gráfico con la cantidad de descargas registradas por minuto en el área
  de consulta y en un radio de 10 km alrededor de la Plaza de Bolívar.

Los datos se consultan directamente en la tabla glm_flashes de PostgreSQL
o se leen desde un archivo CSV mediante la opción --csv. En ambos casos se
seleccionan las descargas de los archivos de la hora pedida.

La conexión a PostgreSQL utiliza las variables de entorno PGHOST, PGPORT,
PGDATABASE, PGUSER y PGPASSWORD. Si no se especifican las cuatro primeras,
se utilizan localhost, el puerto 5432 y geo como nombre de usuario y base
de datos, igual que analisis/conexion.py.

El área de consulta se toma de --bbox o, si no se indica, de la variable
GLM_BBOX, la misma que usa el ETL. Solo define la extensión del mapa: los
datos ya se filtraron por esa área al cargarlos.

El resultado se guarda en etl/mapa_rayos.png.

Uso:
    python etl/mapa_rayos.py --fecha 2026-10-05 --hora 20
    python etl/mapa_rayos.py --fecha 2026-10-05 --hora 20 --csv glm.csv
"""

import argparse
import os
from pathlib import Path

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LogNorm
from matplotlib.patches import Polygon as MPoly
from matplotlib.patches import Rectangle
from shapely.geometry import Point

CARPETA = Path(__file__).resolve().parent

# Plaza de Bolívar, según OpenStreetMap.
PLAZA = (-74.0760, 4.5982)
ANILLOS_KM = (5, 10)

# Área de consulta del ETL, si no se definen --bbox ni GLM_BBOX.
BBOX = os.environ.get("GLM_BBOX") or "-82,-4.3,-66.8,13.5"

# Rótulos de mar, que se escriben en cursiva y en azul.
MARES = {"Océano Pacífico", "Mar Caribe"}


def argumentos():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    p.add_argument("--fecha", required=True, help="Fecha UTC, AAAA-MM-DD")
    p.add_argument("--hora", required=True, type=int, choices=range(24), metavar="HORA",
                   help="Hora UTC, 0 a 23")
    p.add_argument("--bbox", default=BBOX,
                   help="Área de consulta del ETL: oeste,sur,este,norte (GLM_BBOX)")
    p.add_argument("--csv", help="Exportación de glm_flashes, en vez de la base")
    p.add_argument("--limites", default=CARPETA / "limites.gpkg")
    p.add_argument("--salida", default=CARPETA / "mapa_rayos.png")
    return p.parse_args()


def leer_flashes(a):
    """Obtiene las descargas de la hora seleccionada, con las fechas y horas en UTC."""

    inicio = pd.Timestamp(f"{a.fecha} {a.hora:02d}:00", tz="UTC")
    fin = inicio + pd.Timedelta(hours=1)

    # Selecciona las descargas según el nombre de los archivos de origen,
    # siguiendo el mismo criterio del ETL y de la consulta flashes_10km.sql.
    # De esta manera, también se incluyen las descargas que comenzaron
    # instantes antes de la hora seleccionada y quedaron registradas
    # en el primer archivo del periodo.
    patron = f"OR_GLM-L2-LCFA_G19_s{inicio:%Y%j%H}"

    if a.csv:
        d = pd.read_csv(a.csv)
        d["fecha_hora"] = pd.to_datetime(d["fecha_hora"], format="ISO8601", utc=True)

        if "archivo" in d.columns:
            d = d[d["archivo"].str.startswith(patron, na=False)].copy()

        # Sin la columna archivo, se comprueba que el CSV no traiga otras horas.
        # El primer archivo de la hora puede incluir descargas de segundos antes.
        elif ((d["fecha_hora"] < inicio - pd.Timedelta(minutes=1))
              | (d["fecha_hora"] >= fin)).any():
            raise SystemExit(
                "El CSV incluye descargas de otras horas. Se debe exportar con la "
                "columna archivo o solo con los archivos de la hora seleccionada."
            )
    else:
        import psycopg2

        sql = """
            SELECT archivo, flash_id, fecha_hora, energia_j, area_m2, calidad,
                   ST_X(geom) AS lon, ST_Y(geom) AS lat
            FROM glm_flashes
            WHERE archivo LIKE %s
        """

        # Utiliza los mismos parámetros de conexión de analisis/conexion.py.
        # La contraseña se obtiene de la variable de entorno PGPASSWORD.
        conexion = dict(
            host=os.environ.get("PGHOST", "localhost"),
            port=int(os.environ.get("PGPORT", "5432")),
            dbname=os.environ.get("PGDATABASE", "geo"),
            user=os.environ.get("PGUSER", "geo"),
        )
        with psycopg2.connect(**conexion) as con:
            d = pd.read_sql_query(sql, con, params=(patron + "%",))
        d["fecha_hora"] = pd.to_datetime(d["fecha_hora"], utc=True)

    if d.empty:
        raise SystemExit(f"No hay descargas registradas para {a.fecha} a las {a.hora:02d} UTC.")

    # Para el gráfico por minuto se consideran únicamente las descargas
    # cuyo primer evento ocurrió dentro de la hora seleccionada.
    d["en_hora"] = (d["fecha_hora"] >= inicio) & (d["fecha_hora"] < fin)
    return d, inicio


def hora_colombia(inicio):
    """Expresa la hora en Colombia (UTC-5), con la fecha si es otro día que en UTC."""

    col = inicio - pd.Timedelta(hours=5)
    texto = f"{col:%H:%M} a {col + pd.Timedelta(hours=1):%H:%M}"
    if col.date() != inicio.date():
        texto += f" del {col:%d/%m/%Y},"
    return texto + " hora de Colombia"


def rosa(ax, nx, ny, largo=0.055, ancho=0.013):
    """Rosa de los vientos simple en coordenadas del eje."""

    tr = ax.transAxes
    for dx, dy in [(0, 1), (1, 0), (0, -1), (-1, 0)]:
        px, py = -dy, dx
        punta = (nx + dx * largo, ny + dy * largo)
        for lado, color in ((1, "black"), (-1, "white")):
            base = (nx + lado * px * ancho, ny + lado * py * ancho)
            ax.add_patch(MPoly([(nx, ny), punta, base], closed=True, transform=tr,
                               facecolor=color, edgecolor="black", lw=0.5, zorder=12))
    for letra, (dx, dy) in {"N": (0, 1), "E": (1, 0), "S": (0, -1), "O": (-1, 0)}.items():
        ax.text(nx + dx * (largo + 0.022), ny + dy * (largo + 0.022), letra,
                transform=tr, ha="center", va="center", fontsize=7,
                fontweight="bold", zorder=12)


def main():
    a = argumentos()
    oeste, sur, este, norte = map(float, a.bbox.split(","))

    d, inicio = leer_flashes(a)
    puntos = gpd.GeoDataFrame(d, geometry=gpd.points_from_xy(d.lon, d.lat), crs=4326)

    paises = gpd.read_file(a.limites, layer="paises")
    deptos = gpd.read_file(a.limites, layer="departamentos")
    bogota = gpd.read_file(a.limites, layer="bogota_igac")

    # Transforma las coordenadas a MAGNA-SIRGAS 2018 / Origen Nacional
    # (EPSG:9377) para calcular la distancia entre cada descarga y la
    # Plaza de Bolívar. Los resultados se expresan en kilómetros.
    plaza = gpd.GeoSeries([Point(PLAZA)], crs=4326).to_crs(9377)
    puntos["dist_km"] = puntos.to_crs(9377).distance(plaza.iloc[0]) / 1000
    conteo = {r: int((puntos["dist_km"] <= r).sum()) for r in ANILLOS_KM}

    # Construye las áreas de influencia de 5 y 10 km alrededor de la plaza
    # y transforma sus coordenadas a WGS 84 para representarlas en el mapa.
    anillos = gpd.GeoSeries([plaza.iloc[0].buffer(r * 1000) for r in ANILLOS_KM],
                            crs=9377).to_crs(4326)

    fig = plt.figure(figsize=(11.69, 8.27), dpi=200)
    fig.add_artist(Rectangle((0.015, 0.02), 0.97, 0.96, transform=fig.transFigure,
                             fill=False, lw=0.8))

    # Panel 1. Distribución espacial de las descargas eléctricas
    # en el área de consulta.
    ax = fig.add_axes([0.035, 0.205, 0.50, 0.755])
    margen = 1.0
    ax.set_xlim(oeste - margen, este + margen)
    ax.set_ylim(sur - margen, norte + margen)
    ax.set_facecolor("#dfe8ee")
    paises.plot(ax=ax, color="#f1f1ee", edgecolor="#9a9a9a", lw=0.4, zorder=1)
    paises[paises.adm0_a3 == "COL"].plot(ax=ax, color="white", edgecolor="#555555",
                                         lw=0.6, zorder=2)
    deptos.boundary.plot(ax=ax, color="#b5b5b5", lw=0.3, zorder=3)

    hb = ax.hexbin(d.lon, d.lat, gridsize=(95, 55), mincnt=1, cmap="YlOrRd",
                   norm=LogNorm(vmin=1), extent=(oeste, este, sur, norte),
                   linewidths=0, alpha=0.9, zorder=4)
    ax.add_patch(Rectangle((oeste, sur), este - oeste, norte - sur, fill=False,
                           ls=(0, (4, 3)), lw=0.7, edgecolor="#333333", zorder=5))
    ax.text(este - 0.15, norte - 0.15, "Área de consulta", fontsize=6.5,
            ha="right", va="top", color="#333333", zorder=6)

    ax.plot(*PLAZA, marker="s", ms=4, mfc="white", mec="black", mew=0.7, zorder=7)
    ax.annotate("Bogotá", PLAZA, xytext=(5, -2), textcoords="offset points",
                fontsize=7, fontweight="bold", zorder=7)
    for nombre, (x, y) in {"VENEZUELA": (-68.3, 7.4), "BRASIL": (-68.5, -1.2),
                           "PERÚ": (-74.5, -3.3), "ECUADOR": (-79.2, -1.6),
                           "PANAMÁ": (-80.6, 8.4), "COLOMBIA": (-72.6, 2.6),
                           "Océano Pacífico": (-80.5, 3.0), "Mar Caribe": (-77.5, 12.6)}.items():
        estilo = dict(style="italic", color="#4a6a80") if nombre in MARES else \
            dict(color="#555555", fontweight="bold")
        ax.text(x, y, nombre, fontsize=6.5, ha="center", zorder=6, **estilo)

    ax.tick_params(labelsize=6.5)
    ax.set_xticks(np.arange(-82, -64, 4))
    ax.set_xticklabels([f"{abs(v):.0f}° O" for v in ax.get_xticks()])
    ax.set_yticks(np.arange(-4, 16, 4))
    ax.set_yticklabels(["0°" if v == 0 else f"{abs(v):.0f}° {'N' if v > 0 else 'S'}" for v in ax.get_yticks()])
    ax.grid(color="#999999", lw=0.25, ls=":")
    rosa(ax, 0.075, 0.80)

    cax = fig.add_axes([0.62, 0.105, 0.16, 0.012])
    cb = fig.colorbar(hb, cax=cax, orientation="horizontal")
    cb.set_label("Descargas por hexágono (escala logarítmica)", fontsize=6)
    cb.ax.tick_params(labelsize=6)

    # Panel 2. Descargas eléctricas en Bogotá y sus alrededores.
    bx = fig.add_axes([0.575, 0.455, 0.395, 0.505])
    medio = 0.16
    bx.set_xlim(PLAZA[0] - medio, PLAZA[0] + medio)
    bx.set_ylim(PLAZA[1] - medio, PLAZA[1] + medio)
    bx.set_facecolor("#f1f1ee")
    bogota.plot(ax=bx, color="white", edgecolor="#555555", lw=0.6, zorder=1)
    bx.text(0.02, 0.02, "Bogotá D. C. (IGAC)", transform=bx.transAxes, fontsize=6,
            color="#555555", zorder=5,
            bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none", alpha=0.85))
    cerca = puntos[puntos.dist_km <= 25]
    bx.scatter(cerca.lon, cerca.lat, s=6, c="#c0392b", edgecolors="white",
               linewidths=0.3, zorder=3)
    for r, anillo in zip(ANILLOS_KM, anillos):
        x, y = anillo.exterior.xy
        bx.plot(x, y, color="#222222", lw=0.6, ls=(0, (3, 2)), zorder=4)
        bx.text(PLAZA[0], anillo.bounds[3] + 0.003, f"{r} km: {conteo[r]} descargas",
                ha="center", va="bottom", fontsize=6.5, zorder=5,
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.8))
    bx.plot(*PLAZA, marker="s", ms=4, mfc="white", mec="black", mew=0.7, zorder=5)
    bx.annotate("Plaza de Bolívar", PLAZA, xytext=(5, -9), textcoords="offset points",
                fontsize=6.5, zorder=5)
    bx.set_aspect(1 / np.cos(np.radians(PLAZA[1])))
    bx.tick_params(labelsize=6)
    bx.set_xticks(np.round(np.arange(PLAZA[0] - 0.15, PLAZA[0] + 0.16, 0.1), 2))
    bx.set_xticklabels([f"{abs(v):.2f}° O" for v in bx.get_xticks()])
    bx.set_yticks(np.round(np.arange(PLAZA[1] - 0.15, PLAZA[1] + 0.16, 0.1), 2))
    bx.set_yticklabels([f"{v:.2f}° N" for v in bx.get_yticks()])
    bx.grid(color="#999999", lw=0.25, ls=":")

    # Panel 3. Número de descargas eléctricas por minuto.
    tx = fig.add_axes([0.605, 0.235, 0.365, 0.165])
    en_hora = puntos[puntos.en_hora]
    minuto = en_hora["fecha_hora"].dt.minute
    total = minuto.value_counts().reindex(range(60), fill_value=0)
    bogota = minuto[en_hora.dist_km <= 10].value_counts().reindex(range(60), fill_value=0)
    tx.bar(total.index, total.values, width=0.85, color="#e8a33d", label="Área de consulta")
    tx.set_ylabel("Área de consulta", fontsize=6.5)
    tx2 = tx.twinx()
    tx2.plot(bogota.index, bogota.values, color="#c0392b", lw=1.0,
             label="En un radio de 10 km")
    tx2.set_ylabel("En un radio de 10 km", fontsize=6.5, color="#c0392b")
    tx2.tick_params(labelsize=6, colors="#c0392b")
    tx.set_xlim(-0.6, 59.6)
    tx.set_xticks(range(0, 60, 10))
    tx.set_xticklabels([f"{inicio.hour:02d}:{m:02d}" for m in range(0, 60, 10)])
    tx.set_xlabel("Hora de inicio de la descarga (UTC)", fontsize=6.5)
    tx.tick_params(labelsize=6)
    tx.grid(axis="y", color="#999999", lw=0.25, ls=":")
    lineas = tx.get_legend_handles_labels()
    lineas2 = tx2.get_legend_handles_labels()
    tx.legend(lineas[0] + lineas2[0], lineas[1] + lineas2[1], fontsize=6,
              loc="upper left", frameon=False)
    tx.text(0, 1.04, "Descargas eléctricas por minuto", transform=tx.transAxes, fontsize=7,
            fontweight="bold")

    # Información general del mapa, fuentes de datos, sistemas de referencia
    # y autoría.
    fig.add_artist(Rectangle((0.015, 0.02), 0.97, 0.14, transform=fig.transFigure,
                             fill=False, lw=0.8))
    fig.text(0.03, 0.135, "DESCARGAS ELÉCTRICAS DETECTADAS POR EL SENSOR GLM DE GOES-19",
             fontsize=11, fontweight="bold", va="center")
    fig.text(0.03, 0.105,
             f"{inicio:%d/%m/%Y}, {inicio:%H:%M} a {inicio + pd.Timedelta(hours=1):%H:%M} UTC "
             f"({hora_colombia(inicio)}). {len(d):,} descargas dentro del área de consulta."
             .replace(f"{len(d):,}", f"{len(d):,}".replace(",", ".")), fontsize=7.5, va="center")
    fig.text(0.03, 0.058,
             "Fuentes: NOAA GOES-19 GLM-L2-LCFA (s3://noaa-goes19), cargado en glm_flashes por "
             "etl/glm_etl.py.\nLímites: Natural Earth 5.1.1; Bogotá D. C.: IGAC, Cartografía Temática Municipal 2024.\n"
             "Coordenadas en WGS 84 (EPSG:4326). Distancias a la Plaza de Bolívar calculadas en "
             "MAGNA-SIRGAS 2018 / Origen Nacional (EPSG:9377).",
             fontsize=6.3, va="center", linespacing=1.5)
    fig.text(0.97, 0.05, "Elaboró: Lina María Quintero Fonseca, geógrafa\nDiciembre de 2026",
             fontsize=6.3, ha="right", va="center", linespacing=1.5)

    fig.savefig(a.salida, dpi=200)
    print(f"Flashes leídos: {len(d)} | dentro de la hora: {int(d.en_hora.sum())}")
    print(" | ".join(f"a {r} km de la Plaza: {conteo[r]}" for r in ANILLOS_KM))
    print(f"Minuto con más flashes: {inicio.hour:02d}:{int(total.idxmax()):02d} "
          f"({int(total.max())})")
    print(f"Mapa: {a.salida}")


if __name__ == "__main__":
    main()
