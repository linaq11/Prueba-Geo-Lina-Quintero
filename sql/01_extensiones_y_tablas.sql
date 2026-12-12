-- Este script se ejecuta al inicializar la base de datos por primera vez.
-- Habilita las extensiones PostGIS y TimescaleDB y crea las tablas
-- necesarias para el análisis de amenaza de la Parte 3.
--
-- Las coordenadas se almacenan en WGS 84 (EPSG:4326) y se transforman
-- a MAGNA-SIRGAS 2018 / Origen Nacional (EPSG:9377) durante el cálculo
-- de las distancias en metros.

-- PostGIS permite almacenar geometrías y realizar consultas espaciales.
CREATE EXTENSION IF NOT EXISTS postgis;

-- TimescaleDB permite organizar los registros en particiones temporales.
-- En la Parte 4 se utiliza para almacenar las descargas eléctricas
-- en intervalos de un día.
CREATE EXTENSION IF NOT EXISTS timescaledb;

-- Parte 3. Geometrías de referencia
-- Almacena las líneas, multilíneas y polígonos que representan las vías,
-- los ríos, las redes eléctricas y las áreas protegidas del área de estudio.
CREATE TABLE IF NOT EXISTS geometrias_referencia (
    id      integer PRIMARY KEY,
    tipo    text    NOT NULL,
    nombre  text    NOT NULL,
    geom    geometry(Geometry, 4326) NOT NULL
);

-- El índice espacial agiliza las consultas por ubicación.
CREATE INDEX IF NOT EXISTS geometrias_referencia_geom_idx
    ON geometrias_referencia USING gist (geom);

-- Parte 3. Focos de calor
-- Registra la fecha y ubicación de cada foco, la distancia en metros
-- a la geometría más cercana, el identificador de esa geometría y el
-- nivel de amenaza correspondiente.
CREATE TABLE IF NOT EXISTS focos_calor (
    id                    integer PRIMARY KEY,
    fecha                 date    NOT NULL,
    geom                  geometry(Point, 4326) NOT NULL,
    distancia_m           double precision,
    id_geometria_cercana  integer REFERENCES geometrias_referencia (id),
    nivel_amenaza         text CHECK (
        nivel_amenaza IN ('Muy alta', 'Alta', 'Media', 'Baja')
    )
);

CREATE INDEX IF NOT EXISTS focos_calor_geom_idx
    ON focos_calor USING gist (geom);

-- La tabla de descargas eléctricas de la Parte 4 se crea en 03_glm.sql.
