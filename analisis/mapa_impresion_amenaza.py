"""Genera dos mapas para impresión con los resultados del análisis de amenaza.

Los mapas se elaboran en tamaño carta y orientación vertical. Cada uno incluye
el título, la escala, las fuentes de información, las convenciones, el número
de focos por nivel de amenaza y el sistema de referencia cartográfico.

El script utiliza cuatro archivos de la carpeta analisis/:

- entrada.gpkg: delimitación del área de estudio.
- resultados.gpkg: geometrías de referencia y focos de calor clasificados.
- contexto.gpkg: límites departamentales y municipales del IGAC.
- dem.tif: modelo de elevación Copernicus para generar el relieve sombreado.

Los datos se leen directamente de los archivos locales, por lo que no es
necesario conectarse a PostGIS. Se requiere conexión a internet para
descargar los mapas base de Esri.

Se generan dos versiones:

- mapa_amenaza_impresion.png: mapa base gris claro con relieve sombreado.
- mapa_amenaza_impresion_satelital.png: imagen satelital con una capa blanca
  semitransparente para facilitar la lectura de los elementos del mapa.

Uso: python analisis/mapa_impresion_amenaza.py
"""

from datetime import date
from pathlib import Path

import contextily as cx
import geopandas as gpd
import matplotlib
import matplotlib.patheffects as pe
import numpy as np
import rasterio
from matplotlib.colors import LightSource

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.patches import Polygon as MPoly
from matplotlib.patches import Rectangle
from shapely.geometry import box

CARPETA = Path(__file__).resolve().parent
CRS = 9377

# Niveles de amenaza y rangos de distancia establecidos en la prueba.
NIVELES = ["Muy alta", "Alta", "Media", "Baja"]

RANGOS = [
    "menos de 500 m",
    "500 a menos de 2.000 m",
    "2.000 a 5.000 m",
    "más de 5.000 m"
]

COLOR_NIVEL = {
    "Muy alta": "#e11d48",
    "Alta": "#f97316",
    "Media": "#facc15",
    "Baja": "#94a3b8"
}

# Configuración de las dos versiones del mapa para impresión.
# El mapa gris conserva su fondo original. En la versión satelital se aclara
# la imagen para destacar los focos de calor y las geometrías de referencia.
# Las variables velo_dentro y velo_fuera controlan la opacidad de la capa
# blanca dentro y fuera del área de estudio.
VARIANTES = {
    "gris": dict(
        fuente=cx.providers.Esri.WorldGrayCanvas,
        nombre="Esri World Light Gray Canvas",
        color_velo="white",
        velo_dentro=0.0,
        velo_fuera=0.0,
        relieve=True,
        salida="mapa_amenaza_impresion.png"
    ),
    "satelital": dict(
        fuente=cx.providers.Esri.WorldImagery,
        nombre="Esri World Imagery",
        color_velo="white",
        velo_dentro=0.45,
        velo_fuera=0.75,
        relieve=False,
        salida="mapa_amenaza_impresion_satelital.png"
    ),
}

MESES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"
]

# Dimensiones de una hoja tamaño carta en pulgadas.
W, H = 8.5, 11.0

# Posición y tamaño del mapa y del recuadro de información cartográfica.
# Los valores se expresan como proporciones del ancho y el alto de la hoja.
MX, MY, MW, MH = 0.075, 0.315, 0.85, 0.645
CAJ_Y0, CAJ_Y1 = 0.035, 0.282

X_DIV = 0.485    # Límite derecho del recuadro principal.
X_DER = 0.495    # Inicio de los recuadros de la derecha.
Y_DIV = 0.125    # División horizontal de los recuadros de la derecha.
X_DATOS = 0.675  # División entre el resumen y el sistema de referencia.

# Contorno blanco para facilitar la lectura de los textos sobre el mapa.
HALO = [pe.withStroke(linewidth=2.4, foreground="white")]

# Formato numérico con punto como separador de miles.
fmt = lambda v: f"{int(round(v)):,}".replace(",", ".")

# Las áreas protegidas se representan con un relleno verde al 28 % de
# opacidad para conservar la visibilidad del mapa base.
VERDE_RELLENO = (139 / 255, 230 / 255, 100 / 255, 0.28)
VERDE_BORDE = (76 / 255, 175 / 255, 80 / 255)

# Simbología de las geometrías de referencia.
ESTILO = {
    "área protegida": dict(
        facecolor=VERDE_RELLENO,
        edgecolor=VERDE_BORDE,
        linewidth=1.0
    ),
    "río": dict(color="#1f78b4", linewidth=0.8),
    "vía": dict(color="#8c4a2f", linewidth=1.0),
    "red eléctrica": dict(
        color="#222222",
        linewidth=0.8,
        linestyle=(0, (5, 2))
    ),
}

LIMITE_AREA = dict(color="#111111", linewidth=0.8)

# Los límites departamentales y municipales se diferencian mediante
# el grosor de las líneas y el patrón de trazos.
LIMITE_DEPTO = dict(
    color="#4a4a4a",
    linewidth=1.2,
    linestyle=(0, (7, 2, 1.2, 2, 1.2, 2))
)

LIMITE_MPIO = dict(
    color="#7a7a7a",
    linewidth=0.5,
    linestyle=(0, (5, 2, 1, 2))
)

HALO_FINO = [pe.withStroke(linewidth=1.8, foreground="white")]

# Abreviaturas para los nombres más largos del mapa.
CORTO = {
    "Reserva Natural de la Sociedad Civil": "RNSC",
    "Línea de transmisión": "Línea"
}


def corto(nombre):
    """Abrevia los nombres de las geometrías para facilitar su lectura."""

    for largo, abreviado in CORTO.items():
        nombre = nombre.replace(largo, abreviado)

    return nombre


def texto(fig, x, y, s, size=7, negrita=False, ha="center", **kw):
    """Agrega un texto en la posición indicada de la hoja."""

    fig.text(
        x, y, s,
        fontsize=size,
        fontweight="bold" if negrita else "normal",
        ha=ha,
        va="center",
        **kw
    )


def caja(fig, x0, y0, x1, y1, lw=0.8):
    """Dibuja una de las divisiones del recuadro de información cartográfica."""

    fig.add_artist(
        Rectangle(
            (x0, y0),
            x1 - x0,
            y1 - y0,
            transform=fig.transFigure,
            fill=False,
            lw=lw
        )
    )


# Los nombres de los ríos se representan en cursiva azul.
# Los demás elementos utilizan tonos similares a los de su simbología.
ESTILO_ETIQUETA = {
    "vía": dict(color="#6e3a24", fontweight="bold"),
    "río": dict(color="#1f5f99", style="italic", fontweight="bold"),
    "red eléctrica": dict(color="#222222"),
    "área protegida": dict(color="#2e7d32", fontweight="bold"),
}


def ubicar_etiqueta(ax, tipo, nombre, g):
    """Ubica el nombre de cada elemento según la forma de su geometría."""

    estilo = dict(
        fontsize=6,
        ha="center",
        va="center",
        path_effects=HALO_FINO,
        zorder=8,
        **ESTILO_ETIQUETA[tipo]
    )

    # Ubica el nombre de cada área protegida junto al polígono.
    if "Polygon" in g.geom_type:
        x0, y0, x1, y1 = g.bounds

        # Si el polígono está cerca del borde derecho del mapa,
        # el nombre se coloca a su izquierda.
        izquierda = x1 > sum(ax.get_xlim()) / 2 + 30_000

        ax.annotate(
            nombre,
            (x0 if izquierda else x1, (y0 + y1) / 2),
            xytext=(-3 if izquierda else 3, 0),
            textcoords="offset points",
            **{**estilo, "ha": "right" if izquierda else "left"}
        )

        return

    # En las líneas y multilíneas, selecciona el tramo más largo
    # y ubica el nombre cerca de su punto medio.
    parte = max(getattr(g, "geoms", [g]), key=lambda x: x.length)
    largo = parte.length
    p = parte.interpolate(0.5 * largo)

    # Calcula la orientación del trazado para ajustar la rotación del texto.
    a = parte.interpolate(max(0, 0.5 * largo - 3000))
    b = parte.interpolate(min(largo, 0.5 * largo + 3000))

    angulo = np.degrees(np.arctan2(b.y - a.y, b.x - a.x))

    if angulo > 90:
        angulo -= 180
    elif angulo < -90:
        angulo += 180

    # Separa ligeramente el texto de la línea para facilitar su lectura.
    dx = -np.sin(np.radians(angulo)) * 5
    dy = np.cos(np.radians(angulo)) * 5

    ax.annotate(
        nombre,
        (p.x, p.y),
        xytext=(dx, dy),
        textcoords="offset points",
        rotation=angulo,
        rotation_mode="anchor",
        **estilo
    )


def rosa_vientos(ax, nx=0.075, ny=0.915, largo=0.042, ancho=0.010):
    """Dibuja la rosa de los vientos con los cuatro puntos cardinales."""

    tr = ax.transAxes

    # Dibuja las cuatro direcciones principales.
    for dx, dy in [(0, 1), (1, 0), (0, -1), (-1, 0)]:

        px, py = -dy, dx
        punta = (nx + dx * largo, ny + dy * largo)
        izq = (nx + px * ancho, ny + py * ancho)
        der = (nx - px * ancho, ny - py * ancho)

        ax.add_patch(
            MPoly(
                [(nx, ny), punta, izq],
                closed=True,
                transform=tr,
                facecolor="black",
                edgecolor="black",
                lw=0.6,
                zorder=12
            )
        )

        ax.add_patch(
            MPoly(
                [(nx, ny), punta, der],
                closed=True,
                transform=tr,
                facecolor="white",
                edgecolor="black",
                lw=0.6,
                zorder=12
            )
        )

    # Agrega las direcciones intermedias.
    for dx, dy in [(1, 1), (1, -1), (-1, -1), (-1, 1)]:

        punta = (
            nx + dx * largo * 0.45,
            ny + dy * largo * 0.45
        )

        ax.add_patch(
            MPoly(
                [(nx, ny), punta, (nx + dx * ancho * 0.6, ny)],
                closed=True,
                transform=tr,
                facecolor="#555555",
                edgecolor="black",
                lw=0.4,
                zorder=11
            )
        )

    # Identifica los puntos cardinales.
    for letra, (dx, dy) in {
        "N": (0, 1),
        "E": (1, 0),
        "S": (0, -1),
        "O": (-1, 0)
    }.items():

        ax.text(
            nx + dx * (largo + 0.014),
            ny + dy * (largo + 0.014),
            letra,
            transform=tr,
            ha="center",
            va="center",
            fontsize=8.5,
            fontweight="bold",
            path_effects=HALO,
            zorder=13
        )


def barra_escala(fig, escala, xc, y):
    """Dibuja una escala gráfica de 30 km junto con la escala numérica."""

    # Calcula qué proporción del ancho de la hoja representa un kilómetro.
    km = 1000 / escala / 0.0254 / W
    bx = xc - 15 * km

    texto(
        fig, xc, y + 0.011,
        f"ESCALA 1:{fmt(escala)}",
        6.8, True
    )

    marcas = [0, 2.5, 5, 10, 15, 20, 25, 30]

    for i in range(len(marcas) - 1):

        a, b = marcas[i] * km, marcas[i + 1] * km

        fig.add_artist(
            Rectangle(
                (bx + a, y - 0.003),
                b - a,
                0.004,
                transform=fig.transFigure,
                lw=0.4,
                facecolor="black" if i % 2 == 0 else "white",
                edgecolor="black"
            )
        )

    for m in [0, 5, 10, 15, 20, 25, 30]:
        texto(fig, bx + m * km, y - 0.011, str(m), 5.2)

    texto(
        fig,
        bx + 30 * km + 0.012,
        y - 0.001,
        "km",
        5.4,
        style="italic"
    )


def relieve(ax):
    """Genera el relieve sombreado a partir del modelo de elevación Copernicus.

    El mapa para impresión utiliza una exageración vertical de diez veces y una opacidad
    del 30 % para resaltar las variaciones del terreno a la escala de impresión.
    En el mapa interactivo se utiliza una exageración vertical de ocho veces.
    """

    # Lee las elevaciones, la extensión y la resolución del archivo ráster.
    with rasterio.open(CARPETA / "dem.tif") as d:
        elev = d.read(1, masked=True).astype("float32").filled(np.nan)
        x0, y0, x1, y1 = d.bounds
        res = d.res[0]

    # Simula una iluminación desde el noroeste con un ángulo
    # de elevación de 45 grados.
    sombra = LightSource(azdeg=315, altdeg=45).hillshade(
        np.nan_to_num(elev, nan=np.nanmedian(elev)),
        vert_exag=10,
        dx=res,
        dy=res
    )

    # Superpone el relieve sombreado al mapa base.
    ax.imshow(
        sombra,
        extent=(x0, x1, y0, y1),
        cmap="gray",
        vmin=0,
        vmax=1,
        alpha=0.30,
        zorder=1.5,
        interpolation="bilinear"
    )


def limites_admin(ax):
    """Representa los límites departamentales y municipales del IGAC."""

    deptos = gpd.read_file(
        CARPETA / "contexto.gpkg",
        layer="departamentos"
    ).to_crs(CRS)

    mpios = gpd.read_file(
        CARPETA / "contexto.gpkg",
        layer="municipios"
    ).to_crs(CRS)

    mpios.boundary.plot(ax=ax, zorder=2.6, **LIMITE_MPIO)
    deptos.boundary.plot(ax=ax, zorder=2.7, **LIMITE_DEPTO)

    # Reserva un margen de 4 km para separar los nombres
    # de los bordes del mapa.
    vista = box(
        ax.get_xlim()[0],
        ax.get_ylim()[0],
        ax.get_xlim()[1],
        ax.get_ylim()[1]
    ).buffer(-4000)

    # Muestra los nombres de los municipios con más de 150 km²
    # dentro del espacio disponible para los rótulos.
    for nombre, g in zip(
        mpios["nombre"],
        mpios.geometry.intersection(vista)
    ):
        if g.area > 1.5e8:
            p = g.representative_point()

            ax.text(
                p.x, p.y, nombre,
                fontsize=5.6,
                style="italic",
                color="#555555",
                ha="center",
                va="center",
                path_effects=HALO_FINO,
                zorder=7
            )

    # Los nombres de los departamentos se diferencian mediante
    # el uso de mayúsculas y un tamaño de letra mayor.
    for nombre, g in zip(
        deptos["nombre"],
        deptos.geometry.intersection(vista)
    ):
        p = g.representative_point()

        ax.text(
            p.x, p.y + 6000,
            " ".join(nombre.upper()),
            fontsize=8,
            color="#6b6b6b",
            ha="center",
            va="center",
            fontweight="bold",
            path_effects=HALO,
            zorder=7
        )


def dibujar_mapa(fig, area, geometrias, focos, var):
    """Dibuja las capas del mapa y determina la escala de impresión."""

    ax = fig.add_axes([MX, MY, MW, MH])

    # Calcula el centro y las dimensiones del área de estudio.
    x0, y0, x1, y1 = area.total_bounds
    cxm, cym = (x0 + x1) / 2, (y0 + y1) / 2

    ancho_m = MW * W * 0.0254
    alto_m = MH * H * 0.0254

    # Selecciona la primera escala que permita representar toda el área
    # de estudio con un margen adicional.
    for escala in [600_000, 650_000, 700_000, 750_000]:

        if (
            ancho_m * escala > (x1 - x0) * 1.04
            and alto_m * escala > (y1 - y0) * 1.04
        ):
            break

    ax.set_xlim(
        cxm - ancho_m * escala / 2,
        cxm + ancho_m * escala / 2
    )

    ax.set_ylim(
        cym - alto_m * escala / 2,
        cym + alto_m * escala / 2
    )

    # Descarga el mapa base de Esri y lo adapta al sistema
    # de referencia utilizado en el mapa.
    cx.add_basemap(
        ax,
        source=var["fuente"],
        crs=f"EPSG:{CRS}",
        attribution=False
    )

    # En la versión satelital se aclara la imagen mediante una capa
    # blanca semitransparente. La mayor opacidad fuera del área de
    # estudio permite distinguir sus límites.
    vista = box(
        ax.get_xlim()[0],
        ax.get_ylim()[0],
        ax.get_xlim()[1],
        ax.get_ylim()[1]
    )

    poligono = area.geometry.iloc[0]

    if var["velo_fuera"]:
        gpd.GeoSeries(
            [vista.difference(poligono)],
            crs=CRS
        ).plot(
            ax=ax,
            facecolor=var["color_velo"],
            alpha=var["velo_fuera"],
            edgecolor="none",
            zorder=2
        )

    if var["velo_dentro"]:
        gpd.GeoSeries([poligono], crs=CRS).plot(
            ax=ax,
            facecolor=var["color_velo"],
            alpha=var["velo_dentro"],
            edgecolor="none",
            zorder=2
        )

    # El relieve sombreado se incorpora únicamente en la versión gris.
    if var["relieve"]:
        relieve(ax)

    limites_admin(ax)

    area.boundary.plot(ax=ax, zorder=3, **LIMITE_AREA)

    # Representa las geometrías de referencia según su tipo.
    for tipo in ["área protegida", "río", "vía", "red eléctrica"]:

        geometrias[geometrias["tipo"] == tipo].plot(
            ax=ax,
            zorder=4,
            **ESTILO[tipo]
        )

    # Dibuja los focos de menor a mayor nivel de amenaza para que
    # los de mayor categoría queden en primer plano.
    for nivel in reversed(NIVELES):

        focos[focos["nivel_amenaza"] == nivel].plot(
            ax=ax,
            color=COLOR_NIVEL[nivel],
            markersize=8,
            alpha=0.9,
            edgecolor="#1f1f1f",
            linewidth=0.3,
            zorder=5
        )

    # Agrega los nombres de los ríos, las áreas protegidas
    # y las líneas de transmisión eléctrica.
    for tipo, nombre, g in zip(
        geometrias["tipo"],
        geometrias["nombre"],
        geometrias.geometry
    ):
        if tipo != "vía":
            ubicar_etiqueta(ax, tipo, corto(nombre), g)

    # Dibuja una cuadrícula cada 20 km y muestra las coordenadas
    # en metros en los cuatro lados del mapa.
    paso = 20_000

    xs = np.arange(
        np.ceil(ax.get_xlim()[0] / paso) * paso,
        ax.get_xlim()[1],
        paso
    )

    ys = np.arange(
        np.ceil(ax.get_ylim()[0] / paso) * paso,
        ax.get_ylim()[1],
        paso
    )

    ax.set_xticks(xs)
    ax.set_yticks(ys)

    ax.set_xticklabels(
        [fmt(v) for v in xs],
        fontsize=6
    )

    ax.set_yticklabels(
        [fmt(v) for v in ys],
        fontsize=6,
        rotation=90,
        va="center"
    )

    ax.tick_params(
        top=True,
        right=True,
        labeltop=True,
        labelright=True,
        direction="in",
        length=4,
        width=0.6
    )

    ax.grid(color="#999999", lw=0.3, linestyle=":")

    for s in ax.spines.values():
        s.set_linewidth(1.0)

    # Agrega la rosa de los vientos y la fuente del mapa base.
    rosa_vientos(ax)

    ax.text(
        0.006, 0.008,
        f"Mapa base: {var['nombre']}",
        transform=ax.transAxes,
        ha="left",
        va="bottom",
        fontsize=6,
        path_effects=HALO,
        zorder=10
    )

    return escala


def dibujar_recuadro_informacion(fig, focos, escala, var):
    """Organiza la información cartográfica en la sección inferior del mapa."""

    # Título, ubicación y escala.
    caja(fig, MX, CAJ_Y0, X_DIV, CAJ_Y1)

    xm = (MX + X_DIV) / 2

    texto(
        fig, xm, 0.265,
        "NIVEL DE AMENAZA DE LOS FOCOS DE CALOR",
        10, True
    )

    texto(
        fig, xm, 0.249,
        "según la distancia a la geometría de referencia más cercana",
        7.4
    )

    texto(
        fig, xm, 0.232,
        "Orinoquía colombiana (Meta y Casanare)",
        7.6, True
    )

    barra_escala(fig, escala, xm, 0.206)

    # Criterio utilizado para clasificar los focos de calor.
    texto(
        fig, xm, 0.176,
        "CRITERIO DE CLASIFICACIÓN",
        6.8, True
    )

    texto(
        fig, xm, 0.163,
        "El nivel de amenaza se determina a partir de la distancia entre cada",
        6.0
    )

    texto(
        fig, xm, 0.153,
        "foco de calor y la geometría de referencia más cercana.",
        6.0
    )

    texto(
        fig, xm, 0.143,
        "A menor distancia, mayor nivel de amenaza.",
        6.0
    )

    # Fuentes de información.
    texto(fig, xm, 0.121, "FUENTES", 6.8, True)

    texto(
        fig, xm, 0.108,
        "Geometrías de referencia © colaboradores de OpenStreetMap (ODbL),",
        6.0
    )

    texto(
        fig, xm, 0.098,
        "elegidas al azar. Focos de calor generados aleatoriamente (semilla 2026).",
        6.0
    )

    texto(
        fig, xm, 0.088,
        "Límites administrativos: IGAC, Cartografía Temática Municipal 2024.",
        6.0
    )

    texto(
        fig, xm, 0.078,
        ("Relieve: Copernicus DEM GLO-30 (ESA). " if var["relieve"] else "")
        + f"Mapa base: {var['nombre']}",
        6.0
    )

    # Autoría y fecha de elaboración.
    hoy = date.today()

    texto(
        fig, xm, 0.058,
        "Elaboró: Lina María Quintero Fonseca, geógrafa",
        6.0
    )

    texto(
        fig, xm, 0.047,
        f"{MESES[hoy.month - 1].capitalize()} de {hoy.year}",
        6.0
    )

    # Convenciones de los niveles de amenaza y las geometrías de referencia.
    caja(fig, X_DER, Y_DIV, MX + MW, CAJ_Y1)

    texto(
        fig, (X_DER + MX + MW) / 2,
        0.268, "CONVENCIONES", 8, True
    )

    niveles = [
        (
            Line2D(
                [], [],
                marker="o",
                linestyle="",
                markersize=5,
                markerfacecolor=COLOR_NIVEL[n],
                markeredgecolor="#1f1f1f",
                markeredgewidth=0.4
            ),
            f"Amenaza {n.lower()}: {r}"
        )
        for n, r in zip(NIVELES, RANGOS)
    ]

    limites = [
        (
            Line2D([], [], **LIMITE_DEPTO),
            "Límite departamental"
        ),
        (
            Line2D([], [], **LIMITE_MPIO),
            "Límite municipal"
        ),
    ]

    geoms = [
        (
            Patch(
                facecolor=VERDE_RELLENO,
                edgecolor=VERDE_BORDE,
                lw=1.0
            ),
            "Área protegida"
        ),
        (Line2D([], [], **ESTILO["río"]), "Río"),
        (Line2D([], [], **ESTILO["vía"]), "Vía"),
        (
            Line2D([], [], **ESTILO["red eléctrica"]),
            "Línea de transmisión eléctrica"
        ),
        (Line2D([], [], **LIMITE_AREA), "Área de estudio"),
    ]

    if var["relieve"]:
        geoms.append((
            Patch(
                facecolor="#9a9a9a",
                edgecolor="none",
                alpha=0.6
            ),
            "Relieve sombreado (DEM)"
        ))
    else:
        geoms.append((Line2D([], [], linestyle=""), ""))

    items = niveles + limites + geoms

    fig.legend(
        [h for h, _ in items],
        [l for _, l in items],
        loc="center",
        bbox_to_anchor=(0.71, 0.203),
        ncol=2,
        frameon=False,
        fontsize=6.3,
        handlelength=2.4,
        columnspacing=1.2,
        labelspacing=0.7
    )

    # Resumen del número y porcentaje de focos por nivel de amenaza.
    caja(fig, X_DER, CAJ_Y0, X_DATOS, Y_DIV)

    texto(
        fig, (X_DER + X_DATOS) / 2,
        0.112, "FOCOS POR NIVEL", 7.2, True
    )

    conteo = focos["nivel_amenaza"].value_counts()
    total = len(focos)

    for i, nivel in enumerate(NIVELES + ["Total"]):

        n = total if nivel == "Total" else int(conteo.get(nivel, 0))
        yy = 0.096 - i * 0.0115

        texto(
            fig, X_DER + 0.008, yy,
            nivel, 6, nivel == "Total",
            ha="left"
        )

        texto(
            fig, X_DATOS - 0.055, yy,
            fmt(n), 6, True,
            ha="right"
        )

        texto(
            fig, X_DATOS - 0.008, yy,
            f"{100 * n / total:.1f} %".replace(
                ".", ","
            ).replace("100,0", "100"),
            6,
            ha="right"
        )

    # Sistema de referencia y parámetros de la proyección cartográfica.
    caja(fig, X_DATOS, CAJ_Y0, MX + MW, Y_DIV)

    texto(
        fig, (X_DATOS + MX + MW) / 2,
        0.112, "SISTEMA DE REFERENCIA",
        7.2, True
    )

    for i, s in enumerate([
        "MAGNA-SIRGAS 2018 Origen Nacional (EPSG:9377)",
        "Proyección: Transversa de Mercator",
        "Falso Este: 5.000.000 · Falso Norte: 2.000.000",
        "Meridiano central: -73° · Factor: 0,9992",
        "Unidades: metros"
    ]):

        texto(
            fig,
            (X_DATOS + MX + MW) / 2,
            0.096 - i * 0.0115,
            s, 5.6
        )


def main():
    """Lee las capas de entrada y genera las dos versiones del mapa para impresión."""

    plt.rcParams["font.family"] = "Arial"

    # Transforma las capas al sistema de referencia utilizado en el mapa.
    area = gpd.read_file(
        CARPETA / "entrada.gpkg",
        layer="area_estudio"
    ).to_crs(CRS)

    geometrias = gpd.read_file(
        CARPETA / "resultados.gpkg",
        layer="geometrias_referencia"
    ).to_crs(CRS)

    focos = gpd.read_file(
        CARPETA / "resultados.gpkg",
        layer="focos_calor"
    ).to_crs(CRS)

    # Genera un mapa para impresión con cada mapa base.
    for var in VARIANTES.values():

        fig = plt.figure(figsize=(W, H), facecolor="white")

        # Dibuja el marco exterior de la hoja.
        fig.add_artist(
            Rectangle(
                (0.035, 0.02),
                0.93,
                0.96,
                transform=fig.transFigure,
                fill=False,
                lw=1.0
            )
        )

        escala = dibujar_mapa(
            fig, area, geometrias, focos, var
        )

        dibujar_recuadro_informacion(fig, focos, escala, var)

        # Exporta el mapa en formato PNG a 220 puntos por pulgada.
        salida = CARPETA / var["salida"]

        fig.savefig(salida, dpi=220)
        plt.close(fig)

        print(
            f"Mapa guardado en {salida} "
            f"(escala 1:{fmt(escala)})"
        )


if __name__ == "__main__":
    main()
