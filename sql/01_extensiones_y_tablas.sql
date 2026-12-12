-- Se ejecuta una sola vez, al crear el volumen de la base de datos.
-- Crea PostGIS y las tablas que llenan las Partes 3 y 4.
-- Las geometrías se guardan en EPSG:4326; el sistema para medir distancias se decide en la Parte 3.

CREATE EXTENSION IF NOT EXISTS postgis;

-- Parte 3: geometrías de referencia (líneas, multilíneas y polígonos)
CREATE TABLE IF NOT EXISTS geometrias_referencia (
    id      integer PRIMARY KEY,
    tipo    text    NOT NULL,
    nombre  text    NOT NULL,
    geom    geometry(Geometry, 4326) NOT NULL
);
CREATE INDEX IF NOT EXISTS geometrias_referencia_geom_idx
    ON geometrias_referencia USING gist (geom);

-- Parte 3: focos de calor con su nivel de amenaza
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

-- Parte 4: flashes del GLM (GOES-19).
-- La restricción UNIQUE (archivo, flash_id) es la que hace idempotente la carga:
-- el ETL inserta con ON CONFLICT DO NOTHING.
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
CREATE INDEX IF NOT EXISTS glm_flashes_geom_idx
    ON glm_flashes USING gist (geom);
CREATE INDEX IF NOT EXISTS glm_flashes_fecha_hora_idx
    ON glm_flashes (fecha_hora);
