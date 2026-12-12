"""Prepara las capas de contexto cartográfico de los mapas de la Parte 3.

No intervienen en el cálculo de la amenaza; solo se dibujan como referencia.

- Límites departamentales y municipales del IGAC (Cartografía Temática Municipal
  CTM 2024), recortados a la extensión de los mapas. Se guardan en analisis/contexto.gpkg.
- Modelo digital de elevación Copernicus GLO-30 (30 m), leído directamente del
  almacenamiento público de AWS (copernicus-dem-30m) a 90 m, reproyectado a EPSG:9377
  y recortado a la extensión de los mapas. Se guarda en analisis/dem.tif.
- Relieve sombreado calculado del DEM a unos 180 m, en WGS 84, para el mapa interactivo.
  Se guarda en analisis/relieve.png; analisis/relieve.json guarda las coordenadas de
  sus esquinas suroeste y noreste, que ubican la imagen en el mapa.

Los productos ya están en el repositorio, por lo que este script solo hace falta
para regenerarlos. Necesita la geodatabase CTM 2024 del IGAC y conexión a internet.

Uso: python analisis/contexto.py RUTA/CTM2024.gdb
"""

import json
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
from matplotlib.colors import LightSource
from PIL import Image
from rasterio.merge import merge
from rasterio.warp import Resampling, calculate_default_transform, reproject
from shapely.geometry import box

CARPETA = Path(__file__).resolve().parent
CRS = 9377

# Extensión de los mapas: el área de estudio (-72,5 a -71,5; 4 a 5) con un margen para ver el entorno.
LON_MIN, LON_MAX, LAT_MIN, LAT_MAX = -72.75, -71.25, 3.85, 5.15
RES_DEM = 90  # metros por píxel del DEM reproyectado

URL_DEM = ("/vsicurl/https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N{lat:02d}_00_W{lon:03d}_00_DEM/"
           "Copernicus_DSM_COG_10_N{lat:02d}_00_W{lon:03d}_00_DEM.tif")


def limites(gdb):
    """Recorta los departamentos y municipios del IGAC a la vista y los simplifica a 50 m."""
    vista = box(LON_MIN, LAT_MIN, LON_MAX, LAT_MAX)
    salida = CARPETA / "contexto.gpkg"
    salida.unlink(missing_ok=True)
    capas = {
        "departamentos": ("Departamento", {"DeCodigo": "codigo", "DeNombre": "nombre"}),
        "municipios": ("Municipio__Distrito_y_Área_no_municipalizada",
                       {"MpCodigo": "codigo", "MpNombre": "nombre", "Depto": "departamento"}),
    }
    for nombre, (capa, campos) in capas.items():
        crs_capa = gpd.read_file(gdb, layer=capa, rows=1).crs
        g = gpd.read_file(gdb, layer=capa, bbox=tuple(
            gpd.GeoSeries([vista], crs=4326).to_crs(crs_capa).total_bounds))
        g = g[list(campos)].rename(columns=campos).set_geometry(g.geometry).to_crs(4326)
        g = g[g.intersects(vista)]
        g["geometry"] = g.to_crs(CRS).simplify(50).to_crs(4326).intersection(vista)
        g.to_file(salida, layer=nombre, driver="GPKG")
        print(f"{nombre}: {len(g)} ({', '.join(sorted(g['nombre']))})")


def dem():
    """Une las teselas del DEM Copernicus, lo reproyecta a EPSG:9377 y calcula el relieve sombreado."""
    rutas = [URL_DEM.format(lat=lat, lon=lon) for lat in (3, 4, 5) for lon in (73, 72)]
    fuentes = [rasterio.open(r) for r in rutas]
    # Lectura a 3 segundos de arco (unos 90 m): GDAL usa las versiones reducidas que trae el COG.
    # Las teselas no traen valor de "sin dato"; las celdas que ninguna cubre (la última fila y la
    # última columna del recorte) se marcan con -32768 para no confundirlas con cota 0.
    mosaico, transf = merge(fuentes, bounds=(LON_MIN, LAT_MIN, LON_MAX, LAT_MAX), res=3 / 3600,
                            nodata=-32768)
    crs_origen = fuentes[0].crs
    for f in fuentes:
        f.close()
    z = np.where(mosaico[0] == -32768, np.nan, mosaico[0]).astype("float32")

    alto, ancho = z.shape
    destino_t, w, h = calculate_default_transform(crs_origen, f"EPSG:{CRS}", ancho, alto,
                                                  LON_MIN, LAT_MIN, LON_MAX, LAT_MAX, resolution=RES_DEM)
    # Interpolación bilineal: cada píxel toma un promedio ponderado de sus vecinos con dato.
    elev = np.full((h, w), np.nan, dtype="float32")
    reproject(z, elev, src_transform=transf, src_crs=crs_origen, src_nodata=np.nan,
              dst_transform=destino_t, dst_crs=f"EPSG:{CRS}", resampling=Resampling.bilinear,
              dst_nodata=np.nan)
    perfil = dict(driver="GTiff", width=w, height=h, count=1, dtype="int16", crs=f"EPSG:{CRS}",
                  transform=destino_t, nodata=-32768, compress="deflate", predictor=2)
    with rasterio.open(CARPETA / "dem.tif", "w", **perfil) as d:
        d.write(np.where(np.isnan(elev), -32768, np.round(elev)).astype("int16"), 1)
    print(f"DEM: {w} x {h} píxeles de {RES_DEM} m, de {np.nanmin(elev):.0f} a {np.nanmax(elev):.0f} m")

    # Relieve sombreado en WGS 84 para el mapa interactivo, que ubica la imagen por sus esquinas.
    # Se reduce a la mitad (unos 180 m por píxel) para que el archivo pese poco. Luz desde el
    # noroeste a 45° y exageración vertical de 8: la llanura casi no tiene pendiente y sin
    # exagerar el relieve no se distingue. Las celdas sin dato quedan en gris medio, que no
    # cambia el mapa base al mezclarse.
    sombra = LightSource(azdeg=315, altdeg=45).hillshade(z[::2, ::2], vert_exag=8, dx=180, dy=180)
    sombra = np.nan_to_num(sombra, nan=0.5)
    Image.fromarray((sombra * 255).astype("uint8"), mode="L").save(CARPETA / "relieve.png", optimize=True)
    (CARPETA / "relieve.json").write_text(json.dumps([[LAT_MIN, LON_MIN], [LAT_MAX, LON_MAX]]))
    print("Relieve sombreado guardado en relieve.png")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Uso: python analisis/contexto.py RUTA/CTM2024.gdb")
    limites(sys.argv[1])
    dem()
