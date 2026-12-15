# Decisiones técnicas y metodológicas

## 1. Sistema de referencia

Calculé las distancias en MAGNA-SIRGAS 2018 / Origen Nacional (EPSG:9377), ya que es un sistema proyectado para Colombia que permite realizar mediciones en metros. Conservé los datos originales en WGS 84 (EPSG:4326) y transformé las geometrías mediante to_crs() en GeoPandas y ST_Transform() en PostGIS.

Si hubiera calculado directamente las distancias planas en EPSG:4326, habría obtenido valores en grados. Al compararlos con los umbrales definidos en metros, los 1.000 focos habrían quedado clasificados en amenaza muy alta.

## 2. Tipos de geometría

Para las líneas calculé la distancia al punto más cercano de su trazado y para las multilíneas seleccioné la menor distancia entre sus tramos. En los polígonos, los focos exteriores se midieron respecto al límite más cercano, mientras que aquellos ubicados dentro o sobre el borde recibieron una distancia de cero metros, al igual que los situados sobre una línea.

Utilicé las geometrías completas porque medir respecto al centroide de un área protegida podría subestimar la amenaza de un foco ubicado dentro de ella. En caso de empate, seleccioné la geometría de menor identificador. Asimismo, dado que los 2.000 metros aparecen como límite de dos categorías en el enunciado, asigné esta distancia a la categoría media, que comprende desde los 2.000 hasta los 5.000 metros.

## 3. Interpretación de los resultados

De los 1.000 focos simulados, 39 quedaron en amenaza muy alta (3,9 %), 89 en alta, 190 en media y 682 en baja. GeoPandas y PostGIS coincidieron en la clasificación y la geometría más cercana de todos los focos, con una diferencia máxima de distancia inferior a una millonésima de metro.

La línea de transmisión de 115 kV concentró 14 focos de amenaza muy alta y la Ruta Nacional 40 registró 7. En conjunto, representan el 53,8 % de esta categoría.

En un escenario real, priorizaría inicialmente la línea de transmisión por la cantidad de focos cercanos y las posibles afectaciones al suministro eléctrico. Sin embargo, también compararía los focos por kilómetro de infraestructura, puesto que una mayor longitud puede explicar parte de esta concentración. Al tratarse de datos simulados, estos resultados no representan la amenaza real de la zona.

## 4. Evaluación de los umbrales

Los umbrales permiten una primera clasificación por proximidad, aunque dos focos ubicados a 500 metros de una infraestructura pueden presentar condiciones de propagación diferentes según el viento, la humedad y la vegetación circundante.

En la Orinoquía incorporaría especialmente la variación estacional de las superficies inundadas mediante Sentinel-1 y la humedad de la vegetación mediante Sentinel-2. También consideraría la precipitación acumulada, la dirección del viento, la pendiente y la potencia radiativa del fuego.

Para ajustar los umbrales, contrastaría las distancias con perímetros históricos de incendios y evaluaría los resultados con eventos independientes. Asimismo, tendría en cuenta la precisión espacial del sensor, dado que una diferencia de dos metros entre focos ubicados a 499 y 501 metros cambia su clasificación.

## 5. Descargas eléctricas del sensor GLM

Seleccioné el 5 de octubre de 2026 entre las 20:00 y las 21:00 UTC porque, según el IDEAM, durante esa hora se registraron 166 de las 258 descargas detectadas en Bogotá durante la tarde.

Los 180 archivos NetCDF contenían 27.881 descargas dentro del área de consulta. De estas, 28 presentaron un indicador de calidad diferente de cero y ocho comenzaron menos de un segundo antes del inicio del intervalo seleccionado. La descarga más cercana a las geometrías de referencia se registró a 14,5 km de la línea de transmisión de 115 kV.

El sensor GLM detecta actividad eléctrica tanto en las nubes como entre estas y el suelo. Por lo tanto, sus coordenadas no representan necesariamente puntos de impacto sobre la superficie. Para estimar la amenaza, ampliaría el periodo de observación y contrastaría los resultados con redes terrestres de detección de rayos.

## 6. Problema encontrado

Al generar los mapas, el script mapa_amenaza.py presentó un error relacionado con el archivo proj.db. Durante el diagnóstico se identificó que la variable de entorno PROJ_LIB de Windows apuntaba a la instalación de PostgreSQL, cuya versión de la base de datos de PROJ era incompatible con la requerida por Rasterio.

Ajusté temporalmente la configuración desde la terminal para utilizar la base de datos de PROJ correspondiente al entorno de Python. Esto permitió generar los mapas sin modificar permanentemente la configuración de Windows. Documenté la solución en el README.

## 7. Siguiente paso

Con una semana adicional, priorizaría el desarrollo de una API con FastAPI y PostGIS para consultar los resultados directamente desde el mapa interactivo. Actualmente, el archivo HTML muestra los datos disponibles al momento de generarlo, mientras que las descargas eléctricas se actualizan periódicamente.

La API permitiría consultar los registros por periodo, ubicación y distancia a las infraestructuras, e incorporar filtros temporales al mapa. También evaluaría el rendimiento de las consultas mediante `EXPLAIN ANALYZE` y un índice espacial sobre las geometrías en EPSG:9377, teniendo en cuenta que en una hora se almacenaron 27.881 registros. Finalmente, verificaría que los resultados de la API coincidieran con las consultas directas a PostGIS.

Como ampliaciones posteriores, consideraría:

1. **Incorporar los rayos como una segunda amenaza:** calcular la frecuencia de descargas eléctricas cerca de las infraestructuras, normalizada por kilómetro o por área, siguiendo el análisis espacial aplicado a los focos de calor.
2. **Integrar focos de calor reales:** incorporar registros de FIRMS (VIIRS) del mismo periodo de los datos GLM para analizar ambas amenazas de forma conjunta.
3. **Incorporar información de vulnerabilidad:** cruzar los resultados con los centros poblados del DANE para identificar las zonas expuestas y apoyar la priorización territorial.