"""Carga las geometrías de referencia y los focos de calor en PostGIS.

Los datos se leen del archivo analisis/entrada.gpkg. En cada ejecución
se reemplazan los registros anteriores de ambas tablas para evitar duplicados.

La distancia, el identificador de la geometría más cercana y el nivel
de amenaza se calculan posteriormente con analisis/amenaza_postgis.sql.

Antes de ejecutar el script, se debe abrir el túnel SSH y definir
la variable de entorno PGPASSWORD.

Uso: python analisis/cargar_postgis.py
"""

from pathlib import Path

import geopandas as gpd
from geoalchemy2 import Geometry
from sqlalchemy import text

from conexion import motor

ENTRADA = Path(__file__).resolve().parent / "entrada.gpkg"


def main():
    """Lee los datos del GeoPackage, los carga en PostGIS y verifica el número de registros."""

    # Lee ambas capas y ajusta el nombre de la columna de geometría
    # para que coincida con el definido en las tablas de PostGIS.
    geometrias = (
        gpd.read_file(ENTRADA, layer="geometrias_referencia")
        .rename_geometry("geom")
    )

    focos = (
        gpd.read_file(ENTRADA, layer="focos_calor")
        .rename_geometry("geom")
    )

    # Convierte las fechas al formato utilizado en la base de datos.
    focos["fecha"] = focos["fecha"].astype("datetime64[ns]").dt.date

    # Agrupa las operaciones en una sola transacción.
    # Si ocurre un error durante la carga, se revierten los cambios.
    eng = motor()
    with eng.begin() as con:

        # Elimina los registros anteriores antes de cargar los nuevos datos.
        # Primero se eliminan los focos porque pueden hacer referencia
        # a las geometrías almacenadas en la otra tabla.
        con.execute(text("DELETE FROM focos_calor"))
        con.execute(text("DELETE FROM geometrias_referencia"))

        # Carga las vías, los ríos, la red eléctrica y las áreas protegidas.
        geometrias[["id", "tipo", "nombre", "geom"]].to_postgis(
            "geometrias_referencia",
            con,
            if_exists="append",
            dtype={"geom": Geometry("GEOMETRY", srid=4326)}
        )

        # Carga la ubicación, el identificador y la fecha de cada foco de calor.
        focos[["id", "fecha", "geom"]].to_postgis(
            "focos_calor",
            con,
            if_exists="append",
            dtype={"geom": Geometry("POINT", srid=4326)}
        )

        # Consulta el número de registros almacenados en cada tabla.
        n_geom = con.execute(
            text("SELECT count(*) FROM geometrias_referencia")
        ).scalar()

        n_focos = con.execute(
            text("SELECT count(*) FROM focos_calor")
        ).scalar()

    print(f"Geometrías de referencia cargadas: {n_geom}")
    print(f"Focos de calor cargados: {n_focos}")


if __name__ == "__main__":
    main()
