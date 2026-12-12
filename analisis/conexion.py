"""Configura la conexión a la base de datos PostGIS desde Python.

Los datos de conexión se obtienen de las variables de entorno de PostgreSQL:
PGHOST, PGPORT, PGDATABASE, PGUSER y PGPASSWORD.

La contraseña se lee directamente desde PGPASSWORD, sin incluirla en el
código ni en la dirección de conexión.

Para conectarse desde el equipo local, se debe abrir previamente un túnel
SSH hacia el puerto 5432 de la máquina virtual.
"""

import os

from sqlalchemy import create_engine
from sqlalchemy.engine import URL


def motor():
    """Crea el motor de conexión a PostGIS mediante SQLAlchemy."""

    # Si no se definen las variables de entorno, se utilizan los valores
    # predeterminados del proyecto para el servidor, puerto, base de datos y usuario.
    url = URL.create(
        "postgresql+psycopg2",
        host=os.environ.get("PGHOST", "localhost"),
        port=int(os.environ.get("PGPORT", "5432")),
        database=os.environ.get("PGDATABASE", "geo"),
        username=os.environ.get("PGUSER", "geo"),
    )

    return create_engine(url)
