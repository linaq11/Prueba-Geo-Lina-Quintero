"""Parte 3. Clasificación de la amenaza con GeoPandas y Shapely.

Para cada foco de calor, identifica la geometría de referencia más cercana
y asigna un nivel de amenaza según la distancia que los separa.

Las coordenadas se transforman al sistema de referencia MAGNA-SIRGAS /
Origen-Nacional (EPSG:9377) para calcular las distancias en metros.

Si un foco se encuentra dentro de un polígono, en su borde o sobre una
línea, la distancia es de cero metros. Si dos o más geometrías están
a la misma distancia, se selecciona la de menor identificador.

Archivo de entrada: analisis/entrada.gpkg
Archivo de salida: analisis/resultados_python.csv

Uso: python analisis/amenaza_geopandas.py
"""

from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

# Rutas de los archivos y sistema de referencia para calcular las distancias.
CARPETA = Path(__file__).resolve().parent
ENTRADA = CARPETA / "entrada.gpkg"
SALIDA = CARPETA / "resultados_python.csv"
CRS_METRICO = "EPSG:9377"


def nivel_amenaza(distancia_m):
    """Asigna el nivel de amenaza según los rangos definidos en la prueba.

    Muy alta: menos de 500 metros.
    Alta: desde 500 hasta menos de 2.000 metros.
    Media: desde 2.000 hasta 5.000 metros, inclusive.
    Baja: más de 5.000 metros.
    """
    if distancia_m < 500:
        return "Muy alta"
    if distancia_m < 2000:
        return "Alta"
    if distancia_m <= 5000:
        return "Media"
    return "Baja"


def main():
    """Calcula las distancias, clasifica los focos de calor y exporta los resultados."""

    # Lee las dos capas, transforma sus coordenadas al mismo sistema
    # de referencia y ordena los elementos por identificador.
    geometrias = (
        gpd.read_file(ENTRADA, layer="geometrias_referencia")
        .to_crs(CRS_METRICO)
        .sort_values("id")
    )

    focos = (
        gpd.read_file(ENTRADA, layer="focos_calor")
        .to_crs(CRS_METRICO)
        .sort_values("id")
    )

    # Calcula la distancia de cada foco a todas las geometrías de referencia.
    # Cada fila representa un foco y cada columna una geometría.
    distancias = np.column_stack([
        focos.distance(g).to_numpy() for g in geometrias.geometry
    ])

    # Identifica la geometría más cercana a cada foco.
    # En caso de empate, argmin selecciona la primera coincidencia.
    # Como las geometrías están ordenadas por identificador, se elige
    # la que tiene el menor valor de id.
    columna = distancias.argmin(axis=1)

    # Guarda la distancia mínima y el identificador de la geometría
    # más cercana a cada foco de calor.
    resultado = pd.DataFrame({
        "id": focos["id"].to_numpy(),
        "distancia_m": distancias[np.arange(len(focos)), columna],
        "id_geometria_cercana": geometrias["id"].to_numpy()[columna],
    })

    # Asigna el nivel de amenaza a partir de la distancia mínima.
    resultado["nivel_amenaza"] = resultado["distancia_m"].map(nivel_amenaza)

    # Exporta los resultados a un archivo CSV.
    resultado.to_csv(SALIDA, index=False)

    # Muestra el número de focos de calor por nivel de amenaza.
    orden = ["Muy alta", "Alta", "Media", "Baja"]
    print(f"Resultados guardados en {SALIDA}")
    print(resultado["nivel_amenaza"].value_counts().reindex(orden, fill_value=0).to_string())


if __name__ == "__main__":
    main()
