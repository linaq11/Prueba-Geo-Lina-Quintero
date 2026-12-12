-- Este script se ejecuta al inicializar la base de datos por primera vez.
-- Habilita PostGIS y crea las tablas necesarias para las Partes 3 y 4.
-- Las coordenadas se almacenan en el sistema de referencia WGS 84 (EPSG:4326).
-- En la Parte 3 se define el sistema de referencia para calcular las distancias.

CREATE EXTENSION IF NOT EXISTS postgis;

-- Parte 3. Geometrías de referencia
-- Almacena las líneas, multilíneas y polígonos que se utilizan
-- para calcular la distancia a los focos de calor.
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
-- a la geometría más cercana y el nivel de amenaza correspondiente.
CREATE TABLE IF NOT EXISTS focos_calor (
    id                    integer PRIMARY KEY,
    fecha                 date    NOT NULL,
    geom                  geometry(Point, 4326) NOT NULL,
    distancia_m           double precision,
    id_geometria_cercana  integer REFERENCES geometrias_referencia (id),
    nivel_amenaza         text CHECK (nivel_amenaza IN ('Muy alta', 'Alta', 'Media', 'Baja'))
);

CREATE INDEX IF NOT EXISTS focos_calor_geom_idx
    ON focos_calor USING gist (geom);

-- Parte 4. Descargas eléctricas detectadas por el sensor GLM del satélite GOES-19
-- Registra la ubicación, fecha, hora, energía, área y archivo de origen
-- de cada descarga detectada.
-- La combinación del archivo y el identificador de la descarga es única.
-- Al procesar nuevamente un archivo, ON CONFLICT DO NOTHING permite
-- omitir los registros que ya existen en la base de datos.
CREATE TABLE IF NOT EXISTS glm_flashes (
    id          bigserial PRIMARY KEY,
    flash_id    integer          NOT NULL,
    fecha_hora  timestamptz      NOT NULL,
    energia_j   double precision,
    area_m2     double precision,
    archivo     text             NOT NULL,
    geom        geometry(Point, 4326) NOT NULL,
    UNIQUE (archivo, flash_id)
);

-- Estos índices agilizan las consultas por ubicación y por fecha y hora.
CREATE INDEX IF NOT EXISTS glm_flashes_geom_idx
    ON glm_flashes USING gist (geom);

CREATE INDEX IF NOT EXISTS glm_flashes_fecha_hora_idx
    ON glm_flashes (fecha_hora);
