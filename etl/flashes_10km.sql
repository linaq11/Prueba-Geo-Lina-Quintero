-- Parte 4 (opcional). Descargas eléctricas a una distancia de hasta 10 km
-- de las geometrías de referencia de la Parte 3.
--
-- La consulta cuenta las descargas eléctricas detectadas por el sensor GLM
-- en un radio de 10 km de cada vía, río, red eléctrica y área protegida.
--
-- Las coordenadas se transforman a EPSG:9377 para calcular las distancias
-- en metros, siguiendo el mismo criterio utilizado en la Parte 3.
--
-- Se incluyen todos los registros disponibles en la tabla glm_flashes.
-- Para consultar un periodo específico, se puede agregar un filtro
-- por fecha_hora en la condición del JOIN.
--
-- Ejecución desde la carpeta principal del repositorio en la máquina virtual:
-- docker compose exec -T db psql -U geo -d geo < etl/flashes_10km.sql

SELECT
    g.id,
    g.tipo,
    g.nombre,
    COUNT(f.flash_id) AS flashes_10km
FROM geometrias_referencia AS g

-- LEFT JOIN conserva todas las geometrías de referencia, incluso aquellas
-- que no tienen descargas eléctricas dentro de la distancia establecida.
LEFT JOIN glm_flashes AS f
    ON ST_DWithin(
        ST_Transform(f.geom, 9377),
        ST_Transform(g.geom, 9377),
        10000
    )

-- Agrupa las descargas por geometría y ordena los resultados por identificador.
GROUP BY g.id, g.tipo, g.nombre
ORDER BY g.id;
