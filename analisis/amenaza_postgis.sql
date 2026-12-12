-- Parte 3. Clasificación de la amenaza con SQL y PostGIS.
--
-- Para cada foco de calor, identifica la geometría de referencia más cercana
-- y asigna un nivel de amenaza según la distancia que los separa.
--
-- Antes de ejecutar este script, se deben cargar los datos con
-- analisis/cargar_postgis.py y registrar el sistema de referencia
-- EPSG:9377 mediante sql/02_srid_9377.sql.
--
-- Ejecución desde la máquina virtual, en la carpeta principal del repositorio:
-- docker compose exec -T db psql -U geo -d geo < analisis/amenaza_postgis.sql

-- Detiene la ejecución si ocurre un error.
\set ON_ERROR_STOP on

-- Agrupa los cambios en una sola transacción.
BEGIN;

-- Actualiza cada foco de calor con la distancia mínima, el identificador
-- de la geometría más cercana y el nivel de amenaza correspondiente.
UPDATE focos_calor AS f
SET distancia_m          = c.distancia_m,
    id_geometria_cercana = c.id_geometria,

    -- Clasifica la amenaza según los rangos de distancia definidos en la prueba.
    nivel_amenaza        = CASE
        WHEN c.distancia_m < 500   THEN 'Muy alta'
        WHEN c.distancia_m < 2000  THEN 'Alta'
        WHEN c.distancia_m <= 5000 THEN 'Media'
        ELSE 'Baja'
    END
FROM (
    SELECT f2.id AS id_foco, cercana.id_geometria, cercana.distancia_m
    FROM focos_calor AS f2

    -- Para cada foco, busca la geometría de referencia más cercana.
    CROSS JOIN LATERAL (
        SELECT g.id AS id_geometria,

               -- Transforma ambas geometrías a EPSG:9377 para calcular
               -- la distancia en metros. Si el foco está dentro de un
               -- polígono, en su borde o sobre una línea, la distancia es cero.
               ST_Distance(
                   ST_Transform(f2.geom, 9377),
                   ST_Transform(g.geom, 9377)
               ) AS distancia_m

        FROM geometrias_referencia AS g

        -- Ordena las geometrías de menor a mayor distancia y selecciona
        -- la primera. En caso de empate, elige la de menor identificador.
        ORDER BY distancia_m, g.id
        LIMIT 1
    ) AS cercana
) AS c
WHERE f.id = c.id_foco;

-- Guarda los cambios en la base de datos.
COMMIT;

-- Muestra el número de focos de calor por nivel de amenaza,
-- desde la categoría más alta hasta la más baja.
SELECT nivel_amenaza, count(*) AS focos
FROM focos_calor
GROUP BY nivel_amenaza
ORDER BY array_position(
    ARRAY['Muy alta', 'Alta', 'Media', 'Baja'],
    nivel_amenaza
);
