-- Parte 4 (opcional). Descargas eléctricas a una distancia de hasta 10 km
-- de las geometrías de referencia de la Parte 3.
--
-- La consulta cuenta las descargas eléctricas detectadas por el sensor GLM
-- en un radio de 10 km de cada vía, río, red eléctrica y área protegida.
--
-- Las coordenadas se transforman a EPSG:9377 para calcular las distancias
-- en metros, siguiendo el mismo criterio utilizado en la Parte 3.
--
-- La hora se recibe con la variable hora de psql, en UTC. Las descargas
-- se seleccionan por los archivos de esa hora, el mismo criterio del ETL
-- y de glm_horas. Por eso se incluyen las descargas de un archivo de la hora
-- cuyo primer evento ocurrió segundos antes de su inicio.
--
-- Ejecución desde la carpeta principal del repositorio en la máquina virtual:
-- docker compose exec -T db psql -U geo -d geo -v hora='2026-10-05 20:00+00' < etl/flashes_10km.sql

SELECT
    g.id,
    g.tipo,
    g.nombre,
    COUNT(f.flash_id) AS flashes_10km
FROM geometrias_referencia AS g

-- LEFT JOIN conserva todas las geometrías de referencia, incluso aquellas
-- que no tienen descargas eléctricas dentro de la distancia establecida.
-- El nombre de cada archivo GLM incluye el año, el día del año y la hora
-- de inicio en UTC, por ejemplo OR_GLM-L2-LCFA_G19_s2026278200000...
LEFT JOIN glm_flashes AS f
    ON f.archivo LIKE 'OR_GLM-L2-LCFA_G19_s'
        || to_char((:'hora')::timestamptz AT TIME ZONE 'UTC', 'YYYYDDDHH24') || '%'
    AND ST_DWithin(
        ST_Transform(f.geom, 9377),
        ST_Transform(g.geom, 9377),
        10000
    )

-- Agrupa las descargas por geometría y ordena los resultados por identificador.
GROUP BY g.id, g.tipo, g.nombre
ORDER BY g.id;
