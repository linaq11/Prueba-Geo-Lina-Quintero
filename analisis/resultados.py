"""Compara los resultados obtenidos con GeoPandas y PostGIS y genera las tablas, el GeoPackage y el mapa interactivo de la Parte 3.

Para cada foco de calor, compara el nivel de amenaza, la geometría más cercana
y la distancia obtenida con ambos métodos. La tabla resumen y el mapa
interactivo se elaboran a partir de los resultados de PostGIS. El mapa
estático se genera aparte con mapa_amenaza.py.

Antes de ejecutar este script, se deben completar los análisis con
amenaza_geopandas.py y amenaza_postgis.sql, abrir el túnel SSH hacia
PostgreSQL y definir la variable de entorno PGPASSWORD.

El script genera los siguientes archivos en la carpeta analisis/:

- comparacion_conteos.csv: número de focos por nivel de amenaza y método.
- resumen_amenaza.csv: número de focos por geometría más cercana y nivel de amenaza.
- resultados.gpkg: geometrías de referencia y focos clasificados en PostGIS.
- mapa_amenaza.html: mapa interactivo generado a partir de plantilla_mapa.html.

Uso: python analisis/resultados.py
"""

import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import box

from conexion import motor

CARPETA = Path(__file__).resolve().parent
NIVELES = ["Muy alta", "Alta", "Media", "Baja"]

# Distancias en metros que separan los niveles, usadas para dibujar
# las franjas de amenaza en el mapa interactivo.
FRANJAS_M = {"Muy alta": (0, 500), "Alta": (500, 2000), "Media": (2000, 5000)}


def comparar(focos_sql):
    """Compara los resultados de GeoPandas y PostGIS para cada foco de calor."""

    # Si amenaza_postgis.sql no se ha ejecutado, las columnas de resultados
    # están vacías y todos los focos aparecerían como diferencias.
    columnas = ["distancia_m", "id_geometria_cercana", "nivel_amenaza"]

    if focos_sql[columnas].isna().any().any():
        raise ValueError(
            "Hay focos sin clasificar en PostGIS. "
            "Primero se debe ejecutar analisis/amenaza_postgis.sql."
        )

    python = pd.read_csv(CARPETA / "resultados_python.csv")
    sql = pd.DataFrame(focos_sql.drop(columns="geom"))

    # Utiliza el identificador de cada foco para comparar los resultados,
    # aunque estén ordenados de manera diferente.
    # La opción one_to_one comprueba que los identificadores sean únicos
    # en ambos conjuntos de datos.
    m = python.merge(
        sql,
        on="id",
        suffixes=("_py", "_sql"),
        validate="one_to_one"
    )

    # Compara con los focos de entrada, porque comparar solo los dos
    # resultados entre sí no detecta un foco que falte en ambos.
    n_entrada = len(gpd.read_file(CARPETA / "entrada.gpkg", layer="focos_calor"))

    if not len(m) == len(python) == len(sql) == n_entrada:
        raise ValueError(
            f"Se esperaban {n_entrada} focos y se encontraron {len(python)} "
            f"en GeoPandas, {len(sql)} en PostGIS y {len(m)} en ambos."
        )

    # Compara el número de focos asignados a cada nivel de amenaza.
    conteo = pd.DataFrame({
        "GeoPandas": python["nivel_amenaza"].value_counts().reindex(
            NIVELES, fill_value=0
        ),
        "PostGIS": sql["nivel_amenaza"].value_counts().reindex(
            NIVELES, fill_value=0
        ),
    })

    # Calcula la diferencia absoluta entre las distancias obtenidas
    # con ambos métodos.
    dif = (m["distancia_m_py"] - m["distancia_m_sql"]).abs()

    print("== Número de focos por nivel de amenaza")
    print(conteo.to_string())

    print(
        f"Focos con distinto nivel de amenaza: "
        f"{(m['nivel_amenaza_py'] != m['nivel_amenaza_sql']).sum()}"
    )

    print(
        f"Focos con distinta geometría más cercana: "
        f"{(m['id_geometria_cercana_py'] != m['id_geometria_cercana_sql']).sum()}"
    )

    print(
        f"Diferencia máxima entre las distancias calculadas: "
        f"{dif.max():.6e} m"
    )

    conteo.to_csv(
        CARPETA / "comparacion_conteos.csv",
        index_label="nivel_amenaza"
    )


def resumen(focos, geometrias):
    """Resume la cantidad de focos por geometría más cercana y nivel de amenaza."""

    # Cuenta los focos asociados a cada geometría en las cuatro categorías.
    tabla = pd.crosstab(
        focos["id_geometria_cercana"],
        focos["nivel_amenaza"]
    ).reindex(columns=NIVELES, fill_value=0)

    tabla["Total"] = tabla.sum(axis=1)

    # Agrega el nombre y el tipo de cada geometría.
    # Las geometrías sin focos asociados se incluyen con un conteo de cero.
    info = geometrias.set_index("id")[["nombre", "tipo"]]

    tabla = info.join(tabla, how="left").fillna(0)
    tabla[NIVELES + ["Total"]] = tabla[NIVELES + ["Total"]].astype(int)
    tabla.index.name = "id_geometria"

    # Agrega una fila con los totales por nivel de amenaza.
    total = pd.DataFrame(
        [["Total", ""] + tabla[NIVELES + ["Total"]].sum().tolist()],
        columns=tabla.columns,
        index=pd.Index([""], name="id_geometria")
    )

    tabla = pd.concat([tabla, total])
    tabla.to_csv(CARPETA / "resumen_amenaza.csv")

    print("== Focos por geometría más cercana y nivel de amenaza")
    print(tabla.to_string())


def geojson(gdf):
    """Convierte las geometrías y sus atributos al formato GeoJSON."""

    return json.loads(gdf.to_json(drop_id=True))


def con_etiqueta(gdf, vista):
    """Determina dónde ubicar el nombre de cada elemento en el mapa."""

    g = gdf.copy()
    puntos = []

    # Ubica los nombres dentro de la extensión visible del mapa.
    for geom in g.geometry.intersection(vista):

        if geom.is_empty:
            puntos.append(None)

        elif "Polygon" in geom.geom_type:
            puntos.append(geom.representative_point())

        else:
            parte = max(
                getattr(geom, "geoms", [geom]),
                key=lambda x: x.length
            )

            puntos.append(parte.interpolate(0.5, normalized=True))

    g["rot_lat"] = [round(p.y, 5) if p else None for p in puntos]
    g["rot_lon"] = [round(p.x, 5) if p else None for p in puntos]

    return g


def contexto(area):
    """Agrega los límites departamentales y municipales y el relieve preparados con contexto.py."""

    ruta = CARPETA / "contexto.gpkg"

    # Si las capas de contexto no están disponibles, continúa
    # con la generación del mapa sin incorporarlas.
    if not ruta.exists():
        return {}

    vista = area.to_crs(4326).geometry.iloc[0].buffer(0.02)
    datos = {}

    # Lee los límites departamentales y municipales del IGAC.
    for capa in ("departamentos", "municipios"):

        g = gpd.read_file(ruta, layer=capa).to_crs(4326)
        g = con_etiqueta(g, vista)

        # Para facilitar la lectura del mapa, solo se muestran los nombres
        # de los municipios con al menos 150 km² dentro del área de estudio.
        if capa == "municipios":

            pequenos = (
                g.to_crs(9377)
                .intersection(area.to_crs(9377).geometry.iloc[0])
                .area < 1.5e8
            )

            g.loc[pequenos, ["rot_lat", "rot_lon"]] = None

        # contexto.py recorta las capas a un rectángulo. Se envían solo las
        # líneas de límite reales, sin el borde de ese recorte, que en el mapa
        # se vería como un segundo recuadro alrededor del área de estudio.
        borde = box(*g.total_bounds).exterior.buffer(1e-6)
        g = g.set_geometry(g.boundary.difference(borde))

        # Ajusta la precisión de las coordenadas para el mapa interactivo.
        datos[capa] = geojson(
            g[["nombre", "rot_lat", "rot_lon", "geometry"]].set_geometry(
                g.geometry.set_precision(1e-5)
            )
        )

    # Lee las coordenadas que permiten ubicar el relieve sombreado.
    if (CARPETA / "relieve.json").exists():
        datos["relieve"] = json.loads(
            (CARPETA / "relieve.json").read_text()
        )

    return datos


def franjas(geometrias, area):
    """Calcula las franjas de distancia de cada nivel en EPSG:9377.

    Cada franja es el anillo entre dos distancias a la geometría de
    referencia más cercana, recortado al área de estudio. Las geometrías se
    simplifican con una tolerancia de 15 m para facilitar su visualización,
    sin modificar la clasificación de los focos.
    """

    g = geometrias.to_crs(9377).union_all()
    a = area.to_crs(9377).union_all()
    filas = []

    for nivel, (d0, d1) in FRANJAS_M.items():
        anillo = g.buffer(d1)
        if d0:
            anillo = anillo.difference(g.buffer(d0))
        filas.append({
            "nivel": nivel,
            "geometry": anillo.intersection(a).simplify(15)
        })

    f = gpd.GeoDataFrame(filas, crs=9377).to_crs(4326)
    return f.set_geometry(f.geometry.set_precision(1e-5))


def mapa_html(focos, geometrias, area):
    """Genera el mapa interactivo a partir de la plantilla HTML."""

    # Cuenta los focos de amenaza muy alta asociados a cada geometría.
    muy_alta = (
        focos[focos["nivel_amenaza"] == "Muy alta"]
        ["id_geometria_cercana"]
        .value_counts()
    )

    g = con_etiqueta(
        geometrias.to_crs(4326),
        area.to_crs(4326).geometry.iloc[0]
    )

    g["focos_muy_alta"] = g["id"].map(muy_alta).fillna(0).astype(int)

    # Agrega a cada foco el nombre de la geometría más cercana.
    f = focos.copy()

    f["nombre_geometria"] = f["id_geometria_cercana"].map(
        geometrias.set_index("id")["nombre"]
    )

    f["fecha"] = f["fecha"].astype(str)

    # Redondea las distancias a un decimal únicamente para su visualización.
    # Los resultados originales conservan su precisión.
    f["distancia_m"] = f["distancia_m"].round(1)

    # Reúne las capas y los conteos que se mostrarán en el mapa.
    datos = {
        "area": geojson(area),
        "franjas": geojson(franjas(geometrias, area)),
        "geometrias": geojson(
            g.set_geometry(g.geometry.set_precision(1e-6))
        ),
        "focos": geojson(
            f.set_geometry(f.geometry.set_precision(1e-6))
        ),
        "conteo": (
            f["nivel_amenaza"]
            .value_counts()
            .reindex(NIVELES, fill_value=0)
            .to_dict()
        ),
        **contexto(area),
    }

    # Inserta los resultados en la plantilla y guarda el mapa interactivo.
    plantilla = (CARPETA / "plantilla_mapa.html").read_text(
        encoding="utf-8"
    )

    html = plantilla.replace(
        "__DATOS__",
        json.dumps(datos, ensure_ascii=False, separators=(",", ":"))
    )

    (CARPETA / "mapa_amenaza.html").write_text(
        html,
        encoding="utf-8"
    )

    print(f"Mapa interactivo guardado en {CARPETA / 'mapa_amenaza.html'}")


def main():
    """Consulta los resultados de PostGIS y genera las tablas y los mapas."""

    eng = motor()

    # Consulta las geometrías de referencia y los focos de calor clasificados.
    geometrias = gpd.read_postgis(
        "SELECT id, tipo, nombre, geom "
        "FROM geometrias_referencia ORDER BY id",
        eng,
        geom_col="geom"
    )

    focos = gpd.read_postgis(
        "SELECT id, fecha, distancia_m, id_geometria_cercana, "
        "nivel_amenaza, geom FROM focos_calor ORDER BY id",
        eng,
        geom_col="geom"
    )

    # Compara los resultados de GeoPandas y PostGIS.
    comparar(focos)

    # Exporta ambas capas a un mismo GeoPackage.
    # Si existe una versión anterior del archivo, la reemplaza.
    salida = CARPETA / "resultados.gpkg"
    salida.unlink(missing_ok=True)

    geometrias.to_file(
        salida,
        layer="geometrias_referencia",
        driver="GPKG"
    )

    focos.to_file(
        salida,
        layer="focos_calor",
        driver="GPKG"
    )

    print(f"GeoPackage guardado en {salida}")

    # Genera la tabla resumen y el mapa interactivo.
    resumen(focos, geometrias)

    area = gpd.read_file(
        CARPETA / "entrada.gpkg",
        layer="area_estudio"
    )

    mapa_html(focos, geometrias, area)


if __name__ == "__main__":
    main()
