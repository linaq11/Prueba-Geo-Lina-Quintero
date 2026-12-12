-- Parte 4. Descargas eléctricas detectadas por el sensor GLM del satélite GOES-19.
--
-- Este script prepara la tabla de destino para almacenar las descargas eléctricas.
-- Se ejecuta al inicializar la base de datos y al comenzar cada ejecución
-- del proceso ETL (etl/glm_etl.py).

-- Cada registro contiene la ubicación del centroide de la descarga,
-- la fecha y hora del primer evento en UTC, la energía radiante en julios,
-- el área en metros cuadrados, el indicador de calidad y el nombre
-- del archivo NetCDF de origen.
CREATE TABLE IF NOT EXISTS glm_flashes (
    archivo     text             NOT NULL,
    flash_id    integer          NOT NULL,
    fecha_hora  timestamptz      NOT NULL,
    energia_j   double precision,
    area_m2     double precision,
    calidad     smallint,
    geom        geometry(Point, 4326) NOT NULL,

    -- La combinación del archivo de origen, el identificador de la descarga
    -- y la fecha y hora del primer evento identifica cada registro.
    -- TimescaleDB requiere que la columna de partición temporal forme parte
    -- de la restricción de unicidad.
    -- Durante la carga, ON CONFLICT DO NOTHING permite omitir los registros
    -- que ya existen en la base de datos.
    CONSTRAINT glm_flashes_unico UNIQUE (archivo, flash_id, fecha_hora)
);

-- Convierte la tabla en una hipertabla de TimescaleDB que organiza
-- los registros en intervalos de un día para facilitar las consultas
-- por fecha y hora.
SELECT create_hypertable(
    'glm_flashes',
    by_range('fecha_hora', INTERVAL '1 day'),
    if_not_exists => TRUE
);

-- Crea un índice espacial para agilizar las consultas por ubicación.
CREATE INDEX IF NOT EXISTS glm_flashes_geom_idx
    ON glm_flashes USING gist (geom);

-- Registro de las horas procesadas por el ETL, una fila por hora.
-- Permite distinguir una hora sin descargas de una hora que no se procesó,
-- y recuperar las horas pendientes con la opción --pendientes del ETL.
-- Los conteos corresponden a la última ejecución de cada hora.
CREATE TABLE IF NOT EXISTS glm_horas (
    hora_utc          timestamptz PRIMARY KEY,
    archivos          integer     NOT NULL,
    descargas_leidas  integer     NOT NULL,
    descargas_area    integer     NOT NULL,
    registros_nuevos  integer     NOT NULL,

    -- Una hora queda completa cuando se procesaron sus 180 archivos.
    completa          boolean     NOT NULL,
    procesada_en      timestamptz NOT NULL DEFAULT now()
);
