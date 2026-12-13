"""Compara los resultados de GeoPandas y PostGIS y genera los productos de la Parte 3.

Para cada foco de calor, compara el nivel de amenaza, la geometría más cercana
y la distancia obtenida con ambos métodos. La tabla resumen y los mapas
se elaboran a partir de los resultados de PostGIS.

Antes de ejecutar este script, se deben completar los análisis con
amenaza_geopandas.py y amenaza_postgis.sql, abrir el túnel SSH hacia
PostgreSQL y definir la variable de entorno PGPASSWORD.

El script genera los siguientes archivos en la carpeta analisis/:

- comparacion_conteos.csv: número de focos por nivel de amenaza y método.
- resumen_amenaza.csv: número de focos por geometría más cercana y nivel de amenaza.
- resultados.gpkg: geometrías de referencia y focos clasificados en PostGIS.
- mapa_amenaza.png: mapa estático de los resultados.
- mapa_amenaza.html: mapa interactivo generado a partir de plantilla_mapa.html.

Uso: python analisis/resultados.py
"""

import json
from pathlib import Path

import geopandas as gpd
import matplotlib
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from conexion import motor

CARPETA = Path(__file__).resolve().parent
NIVELES = ["Muy alta", "Alta", "Media", "Baja"]

# Colores utilizados para representar los niveles de amenaza.
COLOR_NIVEL = {
    "Muy alta": "#f43f5e",
    "Alta": "#fb923c",
    "Media": "#facc15",
    "Baja": "#94a3b8"
}

FONDO, PANEL, LINEA, TEXTO, TENUE = (
    "#09090b", "#111114", "#2a2a2e", "#f4f4f5", "#a1a1aa"
)

# Simbología de las geometrías de referencia.
ESTILO_GEOM = {
    "área protegida": dict(
        facecolor="#4ade80", edgecolor="#4ade80",
        alpha=0.28, linewidth=1.0
    ),
    "río": dict(color="#38bdf8", linewidth=1.8),
    "vía": dict(color="#e4e4e7", linewidth=1.5, alpha=0.9),
    "red eléctrica": dict(
        color="#c084fc", linewidth=1.5, linestyle="--"
    ),
}


def comparar(focos_sql):
    """Compara los resultados de GeoPandas y PostGIS para cada foco de calor."""

    python = pd.read_csv(CARPETA / "resultados_python.csv")
    sql = pd.DataFrame(focos_sql.drop(columns="geom"))

    # Relaciona los resultados mediante el identificador de cada foco,
    # independientemente del orden de los registros.
    # La opción one_to_one comprueba que los identificadores sean únicos
    # en ambos conjuntos de datos.
    m = python.merge(
        sql,
        on="id",
        suffixes=("_py", "_sql"),
        validate="one_to_one"
    )

    assert len(m) == len(python) == len(sql), \
        "Los resultados de ambos métodos no contienen los mismos focos"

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
        f"{dif.max():.6f} m"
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


def punto_etiqueta(id_geom, g):
    """Determina dónde ubicar el identificador de cada geometría en el mapa."""

    # En los polígonos, selecciona un punto interior.
    if "Polygon" in g.geom_type:
        return g.representative_point()

    # En las líneas y multilíneas, selecciona el tramo más largo
    # y alterna la posición de las etiquetas para reducir superposiciones.
    parte = max(getattr(g, "geoms", [g]), key=lambda x: x.length)

    return parte.interpolate(
        0.08 if id_geom % 2 else 0.7,
        normalized=True
    )


def mapa(focos, geometrias, area):
    """Genera el mapa estático con los identificadores de la tabla resumen."""

    # Configuración general del mapa.
    plt.rcParams.update({
        "text.color": TEXTO,
        "axes.labelcolor": TENUE,
        "xtick.color": TENUE,
        "ytick.color": TENUE,
        "font.size": 10
    })

    fig, ax = plt.subplots(figsize=(10, 8.5), facecolor=FONDO)
    ax.set_facecolor(PANEL)

    for borde in ax.spines.values():
        borde.set_color(LINEA)

    # Dibuja el límite del área de estudio.
    area.boundary.plot(
        ax=ax,
        color=TENUE,
        linewidth=0.8,
        linestyle=(0, (2, 3))
    )

    # Representa las geometrías de referencia según su tipo.
    for tipo, sub in geometrias.groupby("tipo"):
        sub.plot(ax=ax, **ESTILO_GEOM[tipo])

    # Identifica cada geometría con el número correspondiente
    # en la tabla resumen.
    for id_geom, g in zip(geometrias["id"], geometrias.geometry):
        p = punto_etiqueta(id_geom, g)

        ax.annotate(
            str(id_geom),
            (p.x, p.y),
            fontsize=8,
            fontweight="bold",
            ha="center",
            va="center",
            color=FONDO,
            bbox=dict(boxstyle="circle,pad=0.25", fc=TEXTO, ec="none")
        )

    # Dibuja los focos en orden ascendente de amenaza para que los
    # de mayor categoría queden en primer plano.
    for nivel in reversed(NIVELES):
        focos[focos["nivel_amenaza"] == nivel].plot(
            ax=ax,
            color=COLOR_NIVEL[nivel],
            markersize=10,
            edgecolor=FONDO,
            linewidth=0.3
        )

    # Título, extensión del mapa y coordenadas geográficas.
    ax.set_title(
        "Nivel de amenaza de los focos de calor según la distancia a la geometría más cercana\n"
        "Orinoquía (Meta y Casanare), área de 1° × 1°",
        fontsize=11.5,
        color=TEXTO,
        fontweight="bold",
        loc="left",
        pad=12
    )

    ax.set_xlabel("Longitud (°)")
    ax.set_ylabel("Latitud (°)")
    ax.set_xlim(-72.52, -71.48)
    ax.set_ylim(3.98, 5.02)
    ax.set_aspect("equal")
    ax.grid(color=LINEA, linewidth=0.6, linestyle=":")

    # La leyenda incluye el número y porcentaje de focos
    # correspondientes a cada nivel de amenaza.
    conteo = focos["nivel_amenaza"].value_counts()
    total = len(focos)

    leyenda = [
        Line2D(
            [], [],
            marker="o",
            linestyle="",
            markersize=7,
            markerfacecolor=COLOR_NIVEL[n],
            markeredgecolor=FONDO,
            label=(
                f"{n}   {conteo.get(n, 0)} "
                f"({100 * conteo.get(n, 0) / total:.1f} %)"
            ).replace(".", ",")
        )
        for n in NIVELES
    ]

    leyenda += [
        Patch(
            facecolor="#4ade80",
            edgecolor="#4ade80",
            alpha=0.5,
            label="Área protegida"
        ),
        Line2D([], [], color="#38bdf8", linewidth=1.8, label="Río"),
        Line2D([], [], color="#e4e4e7", linewidth=1.5, label="Vía"),
        Line2D(
            [], [],
            color="#c084fc",
            linewidth=1.5,
            linestyle="--",
            label="Línea de transmisión eléctrica"
        ),
    ]

    ley = ax.legend(
        handles=leyenda,
        title="Nivel de amenaza (focos)\ny geometrías de referencia",
        loc="upper left",
        bbox_to_anchor=(1.02, 1),
        frameon=False,
        fontsize=9,
        title_fontsize=9,
        labelcolor=TEXTO
    )

    ley.get_title().set_color(TENUE)

    # Fuentes de información y sistemas de referencia utilizados.
    fig.text(
        0.01, 0.012,
        "Geometrías de referencia © colaboradores de OpenStreetMap (ODbL), elegidas al azar. "
        "Focos de calor simulados con analisis/generar_datos.py (semilla 2026). "
        "Distancias calculadas en PostGIS, en EPSG:9377 "
        "(MAGNA-SIRGAS 2018 / Origen Nacional). "
        "Coordenadas geográficas en WGS 84 (EPSG:4326). "
        "Los números corresponden a los identificadores de la tabla resumen.",
        fontsize=7.5,
        color=TENUE,
        wrap=True
    )

    fig.tight_layout(rect=(0, 0.04, 1, 1))

    # bbox_inches="tight" amplía la imagen para que la leyenda no quede cortada.
    fig.savefig(
        CARPETA / "mapa_amenaza.png",
        dpi=200,
        facecolor=FONDO,
        bbox_inches="tight"
    )

    plt.close(fig)

    print(f"Mapa guardado en {CARPETA / 'mapa_amenaza.png'}")


def geojson(gdf):
    """Convierte las geometrías y sus atributos al formato GeoJSON."""

    return json.loads(gdf.to_json(drop_id=True))


def con_etiqueta(gdf, vista):
    """Calcula las coordenadas donde se mostrará el nombre de cada elemento."""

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
    """Incorpora las capas de referencia cartográfica preparadas con contexto.py."""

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

    # Genera la tabla resumen y los mapas de resultados.
    resumen(focos, geometrias)

    area = gpd.read_file(
        CARPETA / "entrada.gpkg",
        layer="area_estudio"
    )

    mapa(focos, geometrias, area)
    mapa_html(focos, geometrias, area)


if __name__ == "__main__":
    main()
