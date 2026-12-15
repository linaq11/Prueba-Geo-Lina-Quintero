# Prueba técnica 1. Entorno de datos geoespaciales en AWS

Este proyecto reúne las herramientas necesarias para almacenar, administrar y analizar datos geoespaciales en AWS. Incluye la configuración de una máquina virtual, una base de datos espacial con PostGIS y TimescaleDB, una interfaz web de administración con pgAdmin y un servicio de mapas con pg_tileserv.

Sobre este entorno se desarrollan dos procesos de análisis. El primero clasifica la amenaza de los focos de calor según su distancia a las geometrías de referencia. El segundo extrae, transforma y carga (ETL) los datos de descargas eléctricas detectadas por el sensor GLM del satélite GOES-19.

| Amenaza por proximidad a focos de calor (Parte 3) | Descargas eléctricas GLM en 3D (Parte 4) |
| --- | --- |
| [![Mapa interactivo de amenaza por proximidad a focos de calor en Meta y Casanare](docs/portada_amenaza.jpg)](https://linaq11.github.io/Prueba-Geo-Lina-Quintero/analisis/mapa_amenaza.html) | [![Mapa en 3D de las descargas eléctricas GLM agrupadas en hexágonos](docs/portada_rayos_3d.jpg)](https://linaq11.github.io/Prueba-Geo-Lina-Quintero/etl/mapa_rayos_3d.html) |

## Arquitectura

Los scripts de la Parte 3 se ejecutan en el equipo local y llegan a la base de datos por un túnel SSH. La base de datos, pgAdmin, el servicio de mapas y el ETL corren en la máquina virtual, con sus puertos limitados a `127.0.0.1`.

```mermaid
%%{init: {"flowchart": {"curve": "step"}}}%%
flowchart TD
    A("Equipo local") -.->|"SSH"| B("AWS EC2 · Ubuntu")
    B --> C("Docker Compose")

    C --> D("PostgreSQL 17<br/>PostGIS · TimescaleDB")
    C --> E("pgAdmin")
    C --> F("Contenedor ETL")
    C --> G("pg_tileserv<br/>teselas vectoriales")

    E --> D
    G --> D
    I("NOAA · GOES-19") --> F
    F --> D
    D --> P("Consulta a 10 km y<br/>mapa de descargas")

    J("OpenStreetMap") --> K("Python y GeoPandas<br/>10 geometrías y 1.000 focos aleatorios")
    K -.->|"túnel SSH"| D
    D --> L("Análisis espacial en SQL")

    K --> M("Comparación de resultados")
    L -.->|"túnel SSH"| M

    M --> N("GeoPackage y CSV")
    M --> O("Mapas PNG y HTML")

    classDef default fill:#E8F2FC,stroke:#C9DDF2,stroke-width:1px,color:#1F4F7F
    linkStyle default stroke:#8C99A3,stroke-width:1.2px
```

Las líneas punteadas son conexiones desde el equipo local por SSH.

## Requisitos previos

Antes de comenzar, se necesita:

- Una cuenta de AWS con permisos para crear y administrar instancias EC2, grupos de seguridad y pares de llaves, y para leer parámetros públicos de AWS Systems Manager (`ssm:GetParameter`), que `crear_vm.sh` usa para encontrar la imagen de Ubuntu.
- AWS CLI v2 instalado y con una sesión iniciada. La instalación se describe en la [guía oficial de AWS](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html). La sesión se abre con `aws login`, que funciona con la versión 2.43.7; si una versión anterior no reconoce ese comando, se puede usar `aws configure sso` o `aws configure` con llaves de acceso.
- Una terminal Bash. En Windows se puede utilizar Git Bash.
- Las herramientas `ssh`, `scp` y `curl`.
- Python 3.12 o superior (la Parte 3 se ejecutó con Python 3.14) con las librerías de `analisis/requirements.txt`. Se recomienda instalarlas en un entorno virtual.
- Una copia del repositorio en el equipo local:

  ```bash
  git clone https://github.com/linaq11/Prueba-Geo-Lina-Quintero.git
  cd Prueba-Geo-Lina-Quintero
  python -m venv .venv
  source .venv/Scripts/activate   # en Linux o macOS: source .venv/bin/activate
  ```

## Dónde ejecutar los comandos

A lo largo de esta guía se utilizan dos entornos de trabajo. Cada bloque de comandos indica en cuál se ejecuta.

| Entorno | Descripción |
| --- | --- |
| Equipo local | Computador desde el que se crea y administra la máquina virtual. |
| Máquina virtual (VM) | Servidor de AWS al que se accede mediante SSH y donde se ejecutan Docker, PostGIS y pgAdmin. |

Los valores entre los símbolos `<` y `>` deben reemplazarse por los datos correspondientes, sin incluir estos símbolos.

| Valor | Significado |
| --- | --- |
| `<IP>` | Dirección IP pública de la máquina virtual. |
| `<ID>` | Identificador de la instancia EC2. |
| `<IP_VIEJA>` | Dirección IP del equipo que se desea retirar del grupo de seguridad. |

La guía usa los valores predeterminados de `crear_vm.sh`: la VM `prueba-geo`, la llave `~/.ssh/prueba-geo.pem` y el perfil `keraunos`. Si se cambian con las variables `NOMBRE`, `LLAVE` o `PERFIL`, se reemplazan también en los comandos.

`infra/crear_vm.sh` muestra la IP y el identificador de la instancia al terminar. También se pueden consultar en cualquier momento desde el equipo local:

```bash
aws ec2 describe-instances --profile keraunos --region us-east-1 \
  --filters Name=tag:Name,Values=prueba-geo Name=instance-state-name,Values=pending,running,stopping,stopped \
  --query 'Reservations[0].Instances[0].[InstanceId,PublicIpAddress,State.Name]' --output text
```

## Estructura del repositorio

| Ruta | Contenido |
| --- | --- |
| `infra/` | Scripts y documentación para crear y configurar la máquina virtual. |
| `docker-compose.yml` | Configuración de los servicios de base de datos, pgAdmin, mapas y ETL. |
| `.env.example` | Plantilla de credenciales y del área de consulta del ETL. Las credenciales reales se almacenan fuera del repositorio. |
| `sql/` | Scripts de inicialización de la base de datos y creación de las tablas. |
| `pgadmin/servers.json` | Configuración de la conexión entre pgAdmin y PostGIS. |
| `analisis/` | Parte 3: generación de datos, clasificación de la amenaza, resultados y mapa. |
| `etl/` | Parte 4: ETL de descargas eléctricas GLM, imagen de Docker, consulta a 10 km y mapa de las descargas. |
| `docs/` | Capturas de los dos mapas interactivos que se muestran al inicio de este documento. |

## Instalación desde cero

La configuración del entorno y los análisis se realizan en cuatro etapas.

1. **Creación de la máquina virtual (Parte 1).** Seguir las instrucciones de [`infra/README.md`](infra/README.md) para configurar la alerta de presupuesto, crear la máquina virtual con `infra/crear_vm.sh` y preparar el entorno con `infra/setup.sh`.
2. **Configuración de la base de datos (Parte 2).** Desde el equipo local, seguir las instrucciones de la siguiente sección: primero se copian los archivos a la máquina virtual y después se inician los servicios dentro de ella.
3. **Análisis de amenaza (Parte 3).** Seguir la sección [Parte 3](#parte-3-análisis-de-amenaza-por-distancia).
4. **ETL de descargas eléctricas (Parte 4).** Seguir la sección [Parte 4](#parte-4-etl-de-descargas-eléctricas-glm).

## Parte 2. Configuración de PostGIS y pgAdmin con Docker Compose

Docker Compose permite configurar y ejecutar todos los servicios desde un único archivo, `docker-compose.yml`. Cada servicio funciona en un contenedor independiente.

### Servicios

| Servicio | Imagen de Docker | Dirección y puerto en la VM | Función |
| --- | --- | --- | --- |
| `db` | `timescale/timescaledb-ha:pg17.12-ts2.32.3` | `127.0.0.1:5432` | Almacenamiento y consulta de datos espaciales y temporales con PostgreSQL 17, PostGIS 3.7 y TimescaleDB 2.32. |
| `pgadmin` | `dpage/pgadmin4:9.19` | `127.0.0.1:5050` | Administración de la base de datos desde el navegador. |
| `tiles` | `pramsey/pg_tileserv:20250131` | `127.0.0.1:7800` | Publicación de las capas de la Parte 3 como teselas vectoriales, con un visor web (ver [paso 5](#5-capas-de-la-parte-3-como-teselas-vectoriales)). |
| `etl` | Imagen propia basada en `python:3.12-slim` | No publica puertos | ETL de descargas eléctricas de la Parte 4. Solo se ejecuta bajo demanda (ver [Parte 4](#parte-4-etl-de-descargas-eléctricas-glm)). |

La base de datos usaba al principio la imagen `postgis/postgis:17-3.5`. Para la Parte 4 se cambió a `timescale/timescaledb-ha`, que incluye PostGIS y TimescaleDB. Esta imagen guarda los datos en `/home/postgres/pgdata`, por lo que se creó un volumen nuevo, `pgdata_ts`. Antes del cambio se respaldó la base con `pg_dump`; después se volvieron a cargar los datos de la Parte 3, y la clasificación en PostGIS dio el mismo resultado foco por foco que el archivo `analisis/resultados.gpkg`.

### 1. Puesta en marcha

Primero se copian a la máquina virtual, de una sola vez, los archivos que usan las Partes 2, 3 y 4 (alrededor de 1 MB). Desde la carpeta principal del repositorio en el **equipo local**, ejecutar:

```bash
ssh -i ~/.ssh/prueba-geo.pem ubuntu@<IP> "mkdir -p ~/prueba-geo/analisis"
scp -i ~/.ssh/prueba-geo.pem -r \
  docker-compose.yml .env.example .dockerignore sql pgadmin etl infra \
  ubuntu@<IP>:~/prueba-geo/
scp -i ~/.ssh/prueba-geo.pem analisis/amenaza_postgis.sql ubuntu@<IP>:~/prueba-geo/analisis/
ssh -i ~/.ssh/prueba-geo.pem ubuntu@<IP>
```

El último comando abre una sesión en la máquina virtual. Dentro de ella, en la **VM**, ejecutar:

```bash
cd ~/prueba-geo
cp .env.example .env
sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 16)/" .env
sed -i "s/^PGADMIN_DEFAULT_PASSWORD=.*/PGADMIN_DEFAULT_PASSWORD=$(openssl rand -hex 16)/" .env
sed -i "s/^TILES_PASSWORD=.*/TILES_PASSWORD=$(openssl rand -hex 16)/" .env
chmod 600 .env
docker compose up -d
docker compose ps
```

Estos comandos crean el archivo `.env` a partir de la plantilla, generan una contraseña aleatoria para cada servicio y restringen el acceso al archivo a su propietario. Finalmente, inician los contenedores y muestran su estado.

### 2. Configuración y cumplimiento de los requisitos

#### Gestión de credenciales

Las credenciales de PostgreSQL, pgAdmin y del usuario de solo lectura de pg_tileserv se almacenan en el archivo `.env` de la máquina virtual. El repositorio incluye únicamente la plantilla `.env.example` con valores de ejemplo.

#### Almacenamiento persistente

Cada servicio cuenta con un volumen de almacenamiento independiente.

| Volumen | Información almacenada |
| --- | --- |
| `pgdata_ts` | Datos de PostgreSQL, PostGIS y TimescaleDB. |
| `pgadmin_data` | Configuración de pgAdmin. |
| `glm_datos` | Archivos NetCDF descargados por el ETL de la Parte 4. |

Los volúmenes permiten conservar la información al detener, reiniciar o recrear los contenedores.

**Importante:** el comando `docker compose down -v` elimina los volúmenes y los datos almacenados en ellos.

#### Inicialización de la base de datos

La carpeta `sql/` se vincula al directorio `/docker-entrypoint-initdb.d` del contenedor de PostgreSQL. Cuando la base de datos se inicia por primera vez y el volumen está vacío, se ejecutan automáticamente, en orden alfabético, los scripts de esa carpeta.

| Archivo | Función |
| --- | --- |
| `01_extensiones_y_tablas.sql` | Habilita PostGIS y TimescaleDB y crea las tablas de la Parte 3. |
| `02_srid_9377.sql` | Registra el sistema de referencia utilizado para calcular distancias en metros. |
| `03_glm.sql` | Crea la tabla de descargas eléctricas, la convierte en hipertabla de TimescaleDB y crea su índice espacial. También crea la tabla `glm_horas`, que registra las horas procesadas. |
| `04_rol_teselas.sh` | Crea el usuario `teselas`, de solo lectura, que usa pg_tileserv. Solo puede consultar las dos tablas de la Parte 3. |

| Tabla | Contenido | Parte |
| --- | --- | --- |
| `geometrias_referencia` | Líneas, multilíneas y polígonos utilizados para calcular distancias. | 3 |
| `focos_calor` | Ubicación de los focos de calor, distancia a la geometría más cercana y nivel de amenaza. | 3 |
| `glm_flashes` | Ubicación, fecha y hora, energía, área, indicador de calidad y archivo de origen de las descargas eléctricas. | 4 |
| `glm_horas` | Horas procesadas por el ETL: archivos, conteos y si la hora quedó completa. | 4 |

En `glm_flashes`, la restricción `UNIQUE (archivo, flash_id, fecha_hora)` impide registrar dos veces la misma descarga. Esto permite volver a procesar un archivo sin duplicar sus registros cuando se utiliza `ON CONFLICT DO NOTHING`. La restricción incluye `fecha_hora` porque TimescaleDB exige que toda restricción de unicidad contenga la columna de partición temporal.

#### Verificación automática de los servicios

Docker comprueba periódicamente si PostgreSQL está listo para recibir conexiones mediante el comando `pg_isready`.

Cuando la base de datos responde correctamente, Docker inicia pgAdmin y pg_tileserv. Esta condición se configura mediante `healthcheck` y `depends_on` con `condition: service_healthy`.

#### Seguridad y acceso remoto

El acceso a los servicios se restringe mediante dos configuraciones complementarias.

- **Docker:** los puertos 5050, 5432 y 7800 se vinculan a la dirección local de la máquina virtual (`127.0.0.1`).
- **AWS:** el grupo de seguridad permite conexiones SSH por el puerto 22 únicamente desde la dirección IP autorizada.

De esta manera, el acceso remoto a pgAdmin, PostgreSQL y pg_tileserv se realiza mediante un túnel SSH, sin necesidad de abrir sus puertos a internet.

### 3. Acceso a pgAdmin desde el equipo local

El túnel SSH permite acceder a los servicios de la máquina virtual desde el equipo local mediante una conexión cifrada.

Para establecer la conexión, ejecutar el siguiente comando en la terminal del **equipo local** y reemplazar `<IP>` por la dirección IP pública de la máquina virtual.

```bash
ssh -i ~/.ssh/prueba-geo.pem -N -L 5050:127.0.0.1:5050 ubuntu@<IP>
```

La terminal debe permanecer abierta mientras se utiliza pgAdmin.

Una vez establecida la conexión:

1. Abrir [http://localhost:5050](http://localhost:5050) en el navegador.
2. Iniciar sesión con el correo y la contraseña definidos en `PGADMIN_DEFAULT_EMAIL` y `PGADMIN_DEFAULT_PASSWORD`.
3. Seleccionar el servidor **prueba-geo**, que ya se encuentra configurado.
4. Ingresar la contraseña de PostgreSQL definida en `POSTGRES_PASSWORD`.

Para consultar el correo y las contraseñas desde otra terminal del equipo local, ejecutar:

```bash
ssh -i ~/.ssh/prueba-geo.pem ubuntu@<IP> "grep -E 'PASSWORD|EMAIL' ~/prueba-geo/.env"
```

**Nota:** el archivo `pgadmin/servers.json` utiliza `geo` como nombre de usuario y de base de datos, de acuerdo con la plantilla `.env.example`. Si se modifican estos valores en `.env`, también deben actualizarse en `pgadmin/servers.json`.

### 4. Conexión a PostGIS desde QGIS o Python

Para consultar la base de datos desde QGIS o Python en el equipo local, se establece un túnel SSH hacia el puerto 5432 de PostgreSQL.

```bash
ssh -i ~/.ssh/prueba-geo.pem -N -L 5432:127.0.0.1:5432 ubuntu@<IP>
```

Con el túnel activo, se utilizan los siguientes parámetros de conexión:

| Parámetro | Valor |
| --- | --- |
| Servidor | `localhost` |
| Puerto | `5432` |
| Base de datos | `geo` |
| Usuario | `geo` |
| Contraseña | Valor de `POSTGRES_PASSWORD` en `.env` |

### 5. Capas de la Parte 3 como teselas vectoriales

pg_tileserv publica las tablas de PostGIS como teselas vectoriales. Se eligió en lugar de QGIS Server porque lee las tablas directamente, sin un proyecto de QGIS que mantener. Frente a pg_featureserv, que entrega cada consulta completa en GeoJSON, las teselas permiten que el mapa pida solo el área visible, con las geometrías ajustadas a la resolución de cada nivel de zoom.

pg_tileserv publica todas las tablas con geometría que su usuario puede leer. En la primera prueba, con el usuario `geo`, publicó seis capas: las dos de la Parte 3, `glm_flashes` y tres particiones internas de TimescaleDB. Por eso el servicio se conecta con el usuario `teselas`, creado por `sql/04_rol_teselas.sh`, que solo puede consultar `focos_calor` y `geometrias_referencia`.

#### Consulta desde el equipo local

1. **Abrir el túnel hacia pg_tileserv** (equipo local, en una terminal aparte que queda abierta):

   ```bash
   ssh -i ~/.ssh/prueba-geo.pem -N -L 7800:127.0.0.1:7800 ubuntu@<IP>
   ```

2. **Servir el visor** (equipo local, desde la carpeta principal del repositorio, en otra terminal):

   ```bash
   python -m http.server 8765 --directory analisis
   ```

3. **Abrir** [http://localhost:8765/visor_teselas.html](http://localhost:8765/visor_teselas.html) en el navegador.

El paso 2 es necesario: si `visor_teselas.html` se abre directamente desde la carpeta, el navegador se conecta a pg_tileserv pero no carga las teselas.

El visor dibuja las dos capas con la paleta del mapa de la Parte 3. Los focos se colorean por nivel de amenaza, y cada nivel tiene un botón para mostrarlo u ocultarlo. Las geometrías de referencia se distinguen por tipo. Al hacer clic en un foco aparecen su nivel, su distancia, la geometría más cercana y la fecha. Si el túnel está cerrado, el visor lo indica y muestra el comando para abrirlo.

Con el túnel abierto, pg_tileserv responde además en estas direcciones:

| Dirección | Contenido |
| --- | --- |
| [http://localhost:7800](http://localhost:7800) | Lista de capas publicadas. |
| [http://localhost:7800/public.focos_calor.html](http://localhost:7800/public.focos_calor.html) | Visor básico de pg_tileserv para los focos de calor. |
| [http://localhost:7800/public.geometrias_referencia.html](http://localhost:7800/public.geometrias_referencia.html) | Visor básico de pg_tileserv para las geometrías de referencia. |
| `http://localhost:7800/public.focos_calor/{z}/{x}/{y}.pbf` | Teselas de la capa, para MapLibre, OpenLayers o una capa de teselas vectoriales en QGIS. |

El visor básico de pg_tileserv dibuja una capa a la vez, en un solo color, sobre un mapa base de Carto que pide una llave de acceso. Por eso el fondo aparece con el texto «API KEY REQUIRED». Sirve para comprobar que la capa se publica, no para leer el resultado.

#### Base de datos ya creada

`04_rol_teselas.sh` solo se ejecuta al inicializar la base por primera vez. En una máquina virtual que ya tenía la base, se agrega la contraseña al `.env` y se crea el usuario a mano, en la **VM**:

```bash
cd ~/prueba-geo
grep -q '^TILES_PASSWORD=' .env || echo "TILES_PASSWORD=$(openssl rand -hex 16)" >> .env
docker compose up -d
docker compose exec db bash /docker-entrypoint-initdb.d/04_rol_teselas.sh
docker compose restart tiles
```

Si el usuario ya existe, el script no lo vuelve a crear.

### 6. Verificación del funcionamiento

Las siguientes comprobaciones se realizaron en la máquina virtual el 12 de diciembre de 2026, y las del servicio de mapas el 15 de diciembre de 2026. Las que dicen «imagen anterior» se hicieron con `postgis/postgis:17-3.5` y no se repitieron después del cambio a `timescale/timescaledb-ha`; la configuración de puertos y volúmenes de pgAdmin no cambió.

| Comprobación | Resultado |
| --- | --- |
| Estado de los servicios | PostgreSQL disponible (`healthy`) y pgAdmin en ejecución. |
| Versiones | PostgreSQL 17.12, PostGIS 3.7.0 y TimescaleDB 2.32.3. Con la imagen anterior, PostGIS 3.5.2. |
| Creación automática de tablas | `focos_calor` y `geometrias_referencia`, y `glm_flashes` como hipertabla. |
| Puertos habilitados en la máquina virtual | `127.0.0.1:5432` y `127.0.0.1:5050`. |
| Acceso directo desde internet | Puertos 5432 y 5050 cerrados. |
| Acceso mediante túnel SSH | Conexión exitosa a PostGIS, usada para cargar los datos de la Parte 3, y a pgAdmin (HTTP 200, imagen anterior). |
| Persistencia de los datos | El registro de prueba se conservó después de detener y recrear los contenedores con `docker compose down` y `docker compose up` (imagen anterior). |
| Consumo de memoria con ambos servicios activos | 145 MiB PostgreSQL y 237 MiB pgAdmin (`docker stats`); 781 MiB en uso en todo el sistema, de 1,9 GiB (`free -h`). Con la imagen anterior, 552 MB en uso. |
| Capas publicadas por pg_tileserv | 2: `public.focos_calor` y `public.geometrias_referencia`. Con el usuario `geo` eran 6, entre ellas `glm_flashes` y tres particiones internas de TimescaleDB. |
| Teselas en el área de estudio (zoom 7, tesela 38/62) | 45.637 bytes de focos de calor y 5.005 bytes de geometrías de referencia. Fuera del área (tesela 0/0), 0 bytes. La dirección de `glm_flashes` responde 404. |
| Permisos del usuario `teselas` | Lee los 1.000 focos de calor. En `glm_flashes` recibe «permission denied». No tiene permiso para insertar, modificar ni borrar. |
| Inicialización desde cero | En un contenedor temporal con la base vacía, `04_rol_teselas.sh` creó el usuario. Sin `TILES_PASSWORD`, la inicialización se detiene con el mensaje «falta definir TILES_PASSWORD en el archivo .env». |
| Puerto de pg_tileserv | `127.0.0.1:7800`. Sin respuesta desde internet. |
| Visor por túnel SSH | Servido con `http.server`, `analisis/visor_teselas.html` dibuja las dos capas y cuenta 39 focos en amenaza muy alta, 89 en alta, 190 en media y 682 en baja, los mismos de `analisis/resumen_amenaza.csv`. El foco 863 muestra 0 m a la geometría 8, igual que `analisis/resultados_python.csv`. |
| Consumo de memoria con los tres servicios activos | 3,4 MiB pg_tileserv, 40 MiB PostgreSQL y 304 MiB pgAdmin (`docker stats`); 747 MiB en uso en todo el sistema, de 1,9 GiB (`free -h`). |

## Parte 3. Análisis de amenaza por distancia

Se clasifica el nivel de amenaza de 1.000 focos de calor según su distancia a la más cercana de 10 geometrías de referencia. La clasificación se calcula de dos formas independientes, en Python y en SQL sobre PostGIS, y se comparan los resultados.

### Área de estudio

Rectángulo de 1° × 1° en la Orinoquía, entre los departamentos de Meta y Casanare.

| Límite | Valor (WGS 84, EPSG:4326) |
| --- | --- |
| Longitud mínima (oeste) | -72,5° |
| Longitud máxima (este) | -71,5° |
| Latitud mínima (sur) | 4,0° |
| Latitud máxima (norte) | 5,0° |

### Datos de entrada

Las 10 geometrías de referencia son elementos reales de OpenStreetMap, elegidas al azar entre los que hay dentro del área de estudio: vías troncales, primarias, secundarias y terciarias, ríos, líneas de transmisión eléctrica y reservas naturales de la sociedad civil. Antes del sorteo se descartaron las vías de menos de 5 km (calles urbanas), las reservas de menos de 500 ha (no se distinguen a la escala del mapa) y las madreviejas (brazos abandonados de un río). De los 43 elementos con nombre quedaron 22 candidatos (12 ríos, 4 vías, 4 reservas y 2 líneas de transmisión). Entre ellos se hizo un muestreo aleatorio estratificado por tipo, con la semilla 2026 y una cuota fija para cada tipo: 3 vías, 3 ríos, 1 línea de transmisión y 3 áreas protegidas.

Como las líneas de transmisión no tienen nombre en OpenStreetMap, se agruparon por tensión. Por eso la geometría «Línea de transmisión 115 kV» reúne todos los tramos de 115 kV del área, que forman tres trazados de entre 55 y 63 km, y no una sola línea.

Los 1.000 focos de calor se generaron al azar dentro del área de estudio y no corresponden a incendios reales. Por eso los resultados permiten evaluar el procedimiento, pero no representan condiciones reales de amenaza en la Orinoquía.

Las coordenadas originales se almacenaron en WGS 84 (EPSG:4326). Para calcular las distancias en metros se emplea el sistema de referencia proyectado MAGNA-SIRGAS 2018 / Origen Nacional (EPSG:9377).

`analisis/generar_datos.py` descarga los candidatos de la API Overpass de OpenStreetMap la primera vez y los guarda en `analisis/osm_area.geojson`. Las ejecuciones siguientes leen ese archivo, de modo que el resultado es el mismo aunque OpenStreetMap cambie. Los datos de entrada quedan en `analisis/entrada.gpkg`. Datos de OpenStreetMap © colaboradores de OpenStreetMap, licencia ODbL.

| id | Tipo | Nombre | Geometría |
| --- | --- | --- | --- |
| 1 | vía | Algarrobo - Orocué | LineString |
| 2 | vía | Maní - Aguazul | LineString |
| 3 | vía | Ruta Nacional 40 | MultiLineString |
| 4 | río | Río Guirripa | LineString |
| 5 | río | Río Guirriro | LineString |
| 6 | río | Río Muco | LineString |
| 7 | red eléctrica | Línea de transmisión 115 kV | MultiLineString |
| 8 | área protegida | Reserva Natural de la Sociedad Civil Corozito | Polygon |
| 9 | área protegida | Reserva Natural de la Sociedad Civil El Tigrillo | Polygon |
| 10 | área protegida | Reserva Natural de la Sociedad Civil Palmarito Casanare | Polygon |

Los focos tienen fechas entre el 1 de enero y el 31 de marzo de 2026.

Los mapas llevan además tres capas de contexto que no intervienen en el cálculo: los límites departamentales y municipales del IGAC (Cartografía Temática Municipal 2024), el modelo digital de elevación Copernicus GLO-30 a 90 m (`analisis/dem.tif`) y el relieve sombreado que se calcula de él. `analisis/contexto.py` las prepara a partir de la geodatabase del IGAC y del bucket público `copernicus-dem-30m` de AWS. Como los productos ya están en el repositorio, solo hace falta correrlo para regenerarlos.

| Producto | Resolución | Sistema de referencia |
|---|---|---|
| Copernicus GLO-30 original | 1 segundo de arco (unos 30 m) | WGS 84 |
| `analisis/dem.tif` | 90 m | EPSG:9377 |
| `analisis/relieve.png` (mapa interactivo) | unos 180 m | WGS 84 |

El relieve sombreado se calcula con luz desde el noroeste a 45° y con exageración vertical, porque la llanura casi no tiene pendiente: 8 en el mapa interactivo y 10 en el mapa con relieve, donde el sombreado va más tenue. Las teselas de Copernicus no traen valor de «sin dato», así que las celdas que ninguna cubre se marcan como tales al unirlas, para que no entren como cota 0. En el área, el DEM va de 122 a 988 m.

### Clasificación de la amenaza

El nivel de amenaza se asigna según los criterios de la prueba, que se basan exclusivamente en la proximidad espacial de cada foco a la geometría de referencia más cercana.

| Distancia a la geometría más cercana | Nivel de amenaza |
| --- | --- |
| Menos de 500 m | Muy alta |
| Desde 500 m hasta menos de 2.000 m | Alta |
| Desde 2.000 m hasta 5.000 m, inclusive | Media |
| Más de 5.000 m | Baja |

Cuando un foco se encuentra dentro de un polígono, en su borde o sobre una línea, la distancia es de cero metros. En caso de empate entre dos o más geometrías, se selecciona aquella con el menor identificador.

#### Método 1. Análisis espacial con GeoPandas y Shapely

Para determinar el nivel de amenaza de cada foco de calor, se calculó la distancia mínima a las diez geometrías de referencia, correspondientes a vías, ríos, redes eléctricas y áreas protegidas.

Las coordenadas originales, almacenadas en WGS 84 (EPSG:4326), se transformaron a MAGNA-SIRGAS 2018 / Origen Nacional (EPSG:9377) para realizar los cálculos en metros. Para cada foco se seleccionó la geometría más cercana y se asignó el nivel de amenaza según los rangos de la tabla anterior.

El script es `analisis/amenaza_geopandas.py`. Su resultado, `analisis/resultados_python.csv`, contiene un registro por cada foco de calor:

| Campo | Descripción |
| --- | --- |
| `id` | Identificador del foco de calor. |
| `distancia_m` | Distancia en metros a la geometría más cercana. |
| `id_geometria_cercana` | Identificador de la geometría más cercana. |
| `nivel_amenaza` | Categoría de amenaza asignada según la distancia. |

#### Método 2. Análisis espacial con SQL y PostGIS

El segundo método realiza el cálculo directamente en la base de datos mediante las funciones espaciales de PostGIS.

Para cada foco de calor, se transforman las coordenadas al sistema de referencia EPSG:9377 mediante `ST_Transform` y se calcula la distancia a cada geometría de referencia con `ST_Distance`. La consulta selecciona la geometría más cercana y asigna el nivel de amenaza con los mismos rangos de distancia y el mismo criterio de desempate del Método 1.

El script es `analisis/amenaza_postgis.sql`. Los resultados se almacenan en tres columnas de la tabla `focos_calor`:

| Columna | Descripción |
| --- | --- |
| `distancia_m` | Distancia en metros a la geometría más cercana. |
| `id_geometria_cercana` | Identificador de la geometría seleccionada. |
| `nivel_amenaza` | Nivel de amenaza asignado según la distancia. |

Al finalizar, el script muestra el número de focos de calor por nivel de amenaza.

Los dos métodos comparten los datos de entrada, el sistema de referencia, los umbrales y el criterio de desempate. Por eso sus resultados pueden compararse foco por foco: cualquier diferencia se debería a la implementación y no a los criterios.

La base de datos de PostGIS no incluye EPSG:9377. El script `sql/02_srid_9377.sql` lo registra en `spatial_ref_sys` al crear la base. En una base creada antes de agregar este script, se ejecuta a mano (ver el paso 4).

### Ejecución

Todos los comandos se ejecutan desde la carpeta principal del repositorio.

1. **Generar los datos y clasificar con GeoPandas** (equipo local):

   ```bash
   pip install -r analisis/requirements.txt
   python analisis/generar_datos.py
   python analisis/amenaza_geopandas.py
   ```

2. **Abrir el túnel hacia PostGIS** (equipo local, en una terminal aparte que queda abierta):

   ```bash
   ssh -i ~/.ssh/prueba-geo.pem -N -L 5432:127.0.0.1:5432 ubuntu@<IP>
   ```

3. **Cargar los datos en PostGIS** (equipo local). En la Parte 2 la contraseña de la base de datos se guarda en la variable `POSTGRES_PASSWORD` del archivo `.env` de la VM. Los scripts de Python la leen de otra variable, `PGPASSWORD`, en el equipo local, por lo que primero hay que definirla. El siguiente comando la copia desde el `.env` de la VM sin mostrarla en pantalla ni dejarla escrita en el historial de la terminal:

   ```bash
   export PGPASSWORD="$(ssh -i ~/.ssh/prueba-geo.pem ubuntu@<IP> "grep '^POSTGRES_PASSWORD=' ~/prueba-geo/.env | cut -d= -f2")"
   python analisis/cargar_postgis.py
   ```

   Si se conoce la contraseña, también se puede escribir de forma oculta:

   ```bash
   read -rsp "Contraseña de PostgreSQL: " PGPASSWORD
   echo
   export PGPASSWORD
   ```

   Cada ejecución de `cargar_postgis.py` reemplaza los datos de ambas tablas en una sola transacción: si la carga falla, se conservan los datos anteriores. Las columnas de resultados de `focos_calor` quedan vacías hasta ejecutar de nuevo `amenaza_postgis.sql` (paso 4).

4. **Clasificar con SQL en PostGIS** (**VM**). El script ya se copió en la Parte 2, y el sistema de referencia EPSG:9377 lo registró `sql/02_srid_9377.sql` al iniciar la base por primera vez:

   ```bash
   cd ~/prueba-geo
   docker compose exec -T db psql -U geo -d geo < analisis/amenaza_postgis.sql
   ```

   Si la base se creó con una versión anterior de `sql/`, antes se ejecuta `docker compose exec -T db psql -U geo -d geo < sql/02_srid_9377.sql`, que no repite el registro si ya existe.

5. **Comparar y generar los resultados** (equipo local, con el túnel abierto y `PGPASSWORD` definida):

   ```bash
   python analisis/resultados.py
   ```

6. **Generar el mapa estático** (equipo local; no necesita el túnel, lee los GeoPackage, pero sí conexión a internet para descargar el mapa base de Esri):

   ```bash
   python analisis/mapa_amenaza.py
   ```

### Productos

| Archivo | Contenido |
| --- | --- |
| `analisis/entrada.gpkg` | Datos de entrada: área de estudio, geometrías de referencia y focos de calor. |
| `analisis/resultados_python.csv` | Clasificación calculada con GeoPandas. |
| `analisis/resultados.gpkg` | Tablas `geometrias_referencia` y `focos_calor` exportadas desde PostGIS, con `distancia_m`, `id_geometria_cercana` y `nivel_amenaza`. |
| `analisis/comparacion_conteos.csv` | Conteo por nivel de amenaza en cada forma de cálculo. |
| `analisis/resumen_amenaza.csv` | Focos por nivel de amenaza y por geometría más cercana. |
| `analisis/mapa_amenaza.html` | Mapa interactivo: se abre en el navegador, muestra las franjas de 500 m, 2.000 m y 5.000 m alrededor de las geometrías, permite filtrar por nivel, muestra los datos de cada foco y las coordenadas del cursor. Requiere conexión a internet para el mapa base y `analisis/relieve.png` en la misma carpeta: si se copia solo el HTML, el mapa se abre sin el relieve. |
| `analisis/plantilla_mapa.html` | Plantilla del mapa interactivo. `resultados.py` la completa con los datos y genera `mapa_amenaza.html`. |
| `analisis/mapa_amenaza_relieve.png` | Mapa en tamaño carta vertical: grilla en EPSG:9377, rosa de los vientos y recuadro de información cartográfica con escala, convenciones, resumen por nivel y sistema de referencia. |
| `analisis/contexto.gpkg`, `analisis/dem.tif`, `analisis/relieve.png` | Capas de contexto de los mapas: límites del IGAC, DEM Copernicus en EPSG:9377 y relieve sombreado para el mapa interactivo. |

### Resultados

Las dos formas de cálculo dieron el mismo resultado. Ningún foco cambió de nivel ni de geometría más cercana, y la diferencia máxima de distancia entre GeoPandas y PostGIS fue menor a una millonésima de metro.

| Nivel de amenaza | GeoPandas | PostGIS | Porcentaje |
| --- | --- | --- | --- |
| Muy alta | 39 | 39 | 3,9 % |
| Alta | 89 | 89 | 8,9 % |
| Media | 190 | 190 | 19,0 % |
| Baja | 682 | 682 | 68,2 % |
| Total | 1.000 | 1.000 | 100 % |

Focos por geometría más cercana y nivel de amenaza:

| id | Geometría | Tipo | Muy alta | Alta | Media | Baja | Total |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Algarrobo - Orocué | vía | 4 | 6 | 13 | 63 | 86 |
| 2 | Maní - Aguazul | vía | 1 | 6 | 16 | 109 | 132 |
| 3 | Ruta Nacional 40 | vía | 7 | 21 | 52 | 145 | 225 |
| 4 | Río Guirripa | río | 3 | 4 | 8 | 12 | 27 |
| 5 | Río Guirriro | río | 0 | 4 | 8 | 1 | 13 |
| 6 | Río Muco | río | 4 | 1 | 7 | 27 | 39 |
| 7 | Línea de transmisión 115 kV | red eléctrica | 14 | 38 | 59 | 184 | 295 |
| 8 | Reserva Natural de la Sociedad Civil Corozito | área protegida | 3 | 3 | 11 | 100 | 117 |
| 9 | Reserva Natural de la Sociedad Civil El Tigrillo | área protegida | 1 | 2 | 11 | 24 | 38 |
| 10 | Reserva Natural de la Sociedad Civil Palmarito Casanare | área protegida | 2 | 4 | 5 | 17 | 28 |
| | Total | | 39 | 89 | 190 | 682 | 1.000 |

![Mapa de amenaza de los focos de calor](analisis/mapa_amenaza_relieve.png)

## Parte 4. ETL de descargas eléctricas GLM

El proceso ETL (extracción, transformación y carga) descarga, prepara y almacena en PostGIS las descargas eléctricas detectadas por el sensor GLM del satélite GOES-19. Los datos provienen del almacenamiento público de la NOAA en AWS, `s3://noaa-goes19/GLM-L2-LCFA`, que se consulta sin cuenta de AWS.

### Archivos

| Archivo | Función |
| --- | --- |
| `etl/glm_etl.py` | Script del ETL. |
| `etl/requirements.txt` | Dependencias de Python con versiones fijas. |
| `etl/Dockerfile` | Imagen del ETL, basada en `python:3.12-slim`, que corre con un usuario sin privilegios. |
| `.dockerignore` | Excluye de la construcción de la imagen las credenciales, las llaves y los archivos NetCDF. |
| `sql/03_glm.sql` | Tablas `glm_flashes` y `glm_horas`. El ETL lo ejecuta al comenzar cada corrida. |
| `infra/cron_glm.sh` | Ejecución automática cada hora mediante `cron`. |
| `etl/flashes_10km.sql` | Consulta opcional de descargas a 10 km de las geometrías de la Parte 3, para una hora. |
| `etl/mapa_rayos.py` | Mapa de las descargas: densidad, acercamiento a Bogotá y conteo por minuto. |
| `etl/limites.gpkg` | Límites de países, departamentos y Bogotá D. C. usados en el mapa de las descargas. |
| `etl/mapa_rayos_3d.py` | Mapa interactivo en 3D de las descargas, agrupadas en hexágonos. |
| `etl/mapa_rayos_3d.plantilla.html` | Plantilla de la página del mapa en 3D. |
| `etl/mapa_rayos_3d.html` | Mapa en 3D generado para el 5 de octubre de 2026, de 20:00 a 21:00 UTC. |

### Etapas

| Etapa | Procedimiento |
| --- | --- |
| Extracción | Lista los archivos de la hora en el bucket, organizado por año, día del año y hora UTC, y los descarga. Una hora completa tiene 180 archivos de 20 segundos; si hay menos, el ETL lo advierte y procesa los disponibles. Un archivo ya descargado se reutiliza solo si su tamaño coincide con el del bucket, de modo que una descarga interrumpida se repite. |
| Transformación | Lee cada archivo con `xarray`, que aplica los factores de escala y los valores de relleno, y conserva las descargas dentro del área de consulta. De cada una toma la latitud, la longitud, la energía, el área, el indicador de calidad y la fecha y hora del primer evento en UTC. |
| Carga | Inserta los registros con `ON CONFLICT DO NOTHING` en una transacción por hora. Si la carga de una hora falla, no queda ningún registro de esa hora. |
| Registro | Guarda la hora en `glm_horas` con los archivos procesados y los conteos, en la misma transacción que sus descargas. |

Cada ejecución informa los archivos procesados, las descargas leídas, las que quedaron dentro del área de consulta y los registros nuevos.

### Parámetros

La fecha, la hora y el área de consulta se indican por argumento o por variable de entorno; el argumento tiene prioridad. Ninguno está fijo en el código.

| Argumento | Variable de entorno | Descripción | Ejemplo |
| --- | --- | --- | --- |
| `--fecha` | `GLM_FECHA` | Fecha en UTC. | `2026-10-05` |
| `--hora` | `GLM_HORA` | Hora en UTC, de 0 a 23. | `20` |
| `--bbox` | `GLM_BBOX` | Límites del área en grados: oeste,sur,este,norte. | `-82,-4.3,-66.8,13.5` |
| `--carpeta` | `GLM_DIR` | Carpeta de descarga. En el contenedor es `/datos`. | `datos_glm` |
| `--borrar` | | Elimina los archivos NetCDF de la hora al terminar la carga. | |
| `--pendientes` | | Procesa las horas no registradas o incompletas entre las N horas anteriores a la actual, de 1 a 168. Reemplaza a `--fecha` y `--hora`. | `24` |

El área de `.env.example` comprende Colombia continental, San Andrés y Providencia. Al ser un rectángulo, también incluye sectores de países vecinos y zonas marítimas.

### Tabla `glm_flashes`

| Campo | Descripción |
| --- | --- |
| `archivo` | Nombre del archivo NetCDF de origen. |
| `flash_id` | Identificador de la descarga dentro del archivo. |
| `fecha_hora` | Fecha y hora del primer evento de la descarga, en UTC. |
| `energia_j` | Energía radiante, en julios. |
| `area_m2` | Área de la descarga, en metros cuadrados. |
| `calidad` | Indicador de calidad del producto (0 indica buena calidad). Se conserva sin filtrar. |
| `geom` | Centroide de la descarga, en WGS 84 (EPSG:4326). |

La tabla es una hipertabla de TimescaleDB con particiones de un día y tiene un índice espacial GiST.

### Tabla `glm_horas` y recuperación de horas pendientes

Cada hora procesada queda registrada en `glm_horas`, en la misma transacción que sus descargas. Así se distingue una hora sin descargas de una hora que no se procesó.

| Campo | Descripción |
| --- | --- |
| `hora_utc` | Inicio de la hora, en UTC. Es la clave primaria. |
| `archivos` | Archivos procesados en la última ejecución de la hora. |
| `descargas_leidas` | Descargas leídas en todos los archivos. |
| `descargas_area` | Descargas dentro del área de consulta. |
| `registros_nuevos` | Registros insertados en la última ejecución. |
| `completa` | Verdadero cuando se procesaron los 180 archivos de la hora. |
| `procesada_en` | Fecha y hora de la última ejecución. |

Con `--pendientes N`, el ETL revisa las N horas anteriores a la hora en curso y procesa:

- las que no están en `glm_horas`, por ejemplo porque la máquina virtual estuvo apagada;
- las incompletas, solo si la NOAA publicó más archivos de los que se procesaron. El ETL cuenta los archivos del bucket sin descargarlos; si no hay nuevos, omite la hora para no descargarla otra vez en cada ejecución.

Cada hora se confirma por separado: si una falla, las anteriores quedan guardadas. Una hora que todavía no tiene archivos en el bucket queda pendiente para la siguiente ejecución.

La recuperación se probó el 12 de diciembre de 2026 en la máquina virtual, con las horas de 19:00 a 22:00 UTC de ese día:

| Paso | Procedimiento | Resultado |
| --- | --- | --- |
| 1 | Repetir la hora del 5 de octubre con el ETL nuevo. | 0 archivos descargados y 0 registros nuevos. `glm_horas` registra 180 archivos y la hora completa. |
| 2 | Ejecutar `--pendientes 3`. | Procesó las 3 horas: 180, 180 y 178 archivos, con 4.517, 4.841 y 5.834 registros. La hora de las 21:00 quedó incompleta porque la NOAA tenía 178 archivos. |
| 3 | Borrar de las dos tablas las horas de las 19:00 y las 20:00, como si la máquina hubiera estado apagada, y repetir `--pendientes 3`. | Procesó esas dos horas sin volver a descargar y reinsertó los mismos 4.517 y 4.841 registros. |
| 4 | Repetir con `--pendientes 2`: la hora de las 21:00 tiene 178 archivos registrados y 178 en el bucket. | La omitió sin descargar. |
| 5 | Registrar a mano esa hora con 177 archivos y repetir. | La procesó de nuevo: 178 archivos y 0 registros nuevos. |

Los pasos 2 y 3 se ejecutaron antes de agregar la omisión de horas sin archivos nuevos, y en el paso 3 la hora de las 21:00 también se procesó de nuevo, con 0 registros nuevos. Esa repetición motivó la corrección que prueban los pasos 4 y 5: sin ella, con `--borrar`, la tarea programada habría descargado otra vez los 178 archivos de esa hora en cada ejecución durante 24 horas.

Al final no hubo registros repetidos y, en cada hora, el número de registros de `glm_flashes` coincidió con `descargas_area` de `glm_horas`. La prueba se hizo con el script nuevo montado sobre la imagen anterior del ETL. Al terminar se eliminaron los registros de la prueba, 15.192 de `glm_flashes` y 3 filas de `glm_horas`, de modo que la base volvió a tener solo la hora del 5 de octubre antes de instalar la tarea programada.

### Ejecución

Los archivos de la Parte 4 (`etl/`, `infra/cron_glm.sh` y `sql/03_glm.sql`) ya se copiaron a la máquina virtual en la Parte 2.

En la **VM**, si el archivo `.env` se creó con una plantilla anterior a la Parte 4, se le agrega el área de consulta. Después se construye la imagen y se procesa una hora:

```bash
cd ~/prueba-geo
grep -q '^GLM_BBOX=' .env || echo 'GLM_BBOX=-82,-4.3,-66.8,13.5' >> .env
docker compose build etl
docker compose run --rm etl --fecha 2026-10-05 --hora 20
```

Al terminar, Docker elimina el contenedor del ETL. Los registros quedan en PostgreSQL y los archivos descargados en el volumen `glm_datos`, salvo que se use `--borrar`. Para comprobar la idempotencia se repite el mismo comando: la segunda corrida debe informar `Registros nuevos: 0`.

### Resultados de la ejecución

Se procesó el 5 de octubre de 2026 entre las 20:00 y las 21:00 UTC, el 12 de diciembre de 2026 en la máquina virtual.

| Resultado | Primera corrida | Segunda corrida |
| --- | --- | --- |
| Archivos procesados | 180 de 180 | 180 (0 descargados de nuevo) |
| Descargas leídas, disco completo | 191.000 | 191.000 |
| Descargas dentro del área de consulta | 27.881 | 27.881 |
| Registros nuevos | 27.881 | 0 |
| Duración, del inicio al resumen del registro | 10 s | 8 s |

Otros datos de la tabla después de las dos corridas:

- 27.881 registros de 180 archivos, en una sola partición de TimescaleDB.
- Indicador de calidad: 27.853 registros con 0 (buena calidad) y 28 con 3, que corresponde a descargas con más eventos que el umbral del producto.
- 8 registros tienen la hora del primer evento a las 19:59:59 UTC, antes del inicio de la hora. El ETL define la hora por los archivos y no por la hora de cada descarga: el primer archivo de la hora empieza a las 20:00:00 y contiene descargas cuyo primer evento ocurrió segundos antes.

### Automatización con cron

El script `infra/cron_glm.sh` ejecuta el ETL con `--pendientes 24 --borrar`: procesa las horas de las últimas 24 que no están registradas o que quedaron incompletas y tienen archivos nuevos en el bucket, y elimina los NetCDF al terminar, porque cada hora ocupa unos 70 MB. Se programa en el minuto 10 de cada hora para dejar un margen a la publicación de los archivos. Por ejemplo, la ejecución de las 22:10 UTC procesa la hora de 21:00 a 22:00 UTC y cualquier hora pendiente desde las 22:00 UTC del día anterior.

En la **VM**, se agrega la tarea a la tabla de cron sin abrir un editor y se comprueba que quedó registrada:

```bash
(crontab -l 2>/dev/null; echo '10 * * * * bash /home/ubuntu/prueba-geo/infra/cron_glm.sh >> /home/ubuntu/glm_cron.log 2>&1') | crontab -
crontab -l
```

El archivo `~/glm_cron.log` aparece después de la primera ejecución, en el siguiente minuto 10. Para no esperarla, se puede ejecutar la tarea una vez a mano; procesa hasta 24 horas, en 3 a 8 minutos según los créditos de CPU de la VM:

```bash
bash ~/prueba-geo/infra/cron_glm.sh >> ~/glm_cron.log 2>&1
tail -n 20 ~/glm_cron.log
```

La tarea solo corre mientras la máquina virtual está encendida. Al encenderla, la primera ejecución recupera las horas faltantes de las últimas 24. Las anteriores no se recuperan solas, pero se pueden procesar con `--fecha` y `--hora`, o con `--pendientes` hasta 168 horas.

La tarea se instaló en la máquina virtual el 12 de diciembre de 2026. Su primera ejecución, a las 23:10 UTC, encontró pendientes las 24 horas anteriores, de las 23:00 UTC del 11 de diciembre a las 23:00 UTC del 12, y las procesó en 2 minutos y 48 segundos:

| Resultado | Valor |
| --- | --- |
| Horas procesadas | 24 de 24, sin errores |
| Horas completas | 21 |
| Horas incompletas | 3: las de las 03:00 y las 10:00 UTC, con 179 archivos, y la de las 21:00 UTC, con 178 |
| Archivos procesados | 4.316 |
| Registros nuevos en `glm_flashes` | 57.062 |
| Registros repetidos | 0 |
| Horas en que `glm_flashes` y `descargas_area` de `glm_horas` no coinciden | 0 |
| Archivos NetCDF de esas horas que quedaron en disco | 0, por `--borrar` |

Las ejecuciones siguientes revisan esas tres horas incompletas y solo las procesan de nuevo si la NOAA publica los archivos que faltan. Con la tarea instalada, `glm_flashes` deja de contener solo la hora del 5 de octubre: después de esta ejecución tenía 84.943 registros, los 27.881 de esa hora y los 57.062 de las 24 horas procesadas.

### Consulta de descargas a 10 km de las geometrías de la Parte 3

La consulta `etl/flashes_10km.sql` cuenta cuántas descargas se encuentran a una distancia de hasta 10 km de cada geometría de referencia, con `ST_DWithin` en EPSG:9377. El `LEFT JOIN` conserva las geometrías sin descargas cercanas, con conteo cero. A diferencia de la Parte 3, una misma descarga puede contarse en varias geometrías.

La hora se indica con la variable `hora` de `psql`, en UTC. La consulta selecciona las descargas por los archivos de esa hora, el mismo criterio del ETL y de `glm_horas`, y no por `fecha_hora`: así incluye las 8 descargas de las 19:59:59 que pertenecen al primer archivo de la hora. Sin la variable, `psql` termina con un error de sintaxis.

```bash
docker compose exec -T db psql -U geo -d geo -v hora='2026-10-05 20:00+00' < etl/flashes_10km.sql
```

Con la hora del 5 de octubre, seleccionada por sus archivos (27.881 registros), las 10 geometrías tienen cero descargas a 10 km. Para comprobar que el resultado no se debe a un error de la consulta, se calculó la distancia a la descarga más cercana y el número de descargas a 50 km:

| id | Geometría | Descarga más cercana (km) | Descargas a 50 km |
| --- | --- | --- | --- |
| 1 | Algarrobo - Orocué | 44,8 | 2 |
| 2 | Maní - Aguazul | 84,7 | 0 |
| 3 | Ruta Nacional 40 | 31,3 | 80 |
| 4 | Río Guirripa | 40,7 | 2 |
| 5 | Río Guirriro | 51,9 | 0 |
| 6 | Río Muco | 36,9 | 35 |
| 7 | Línea de transmisión 115 kV | 14,5 | 232 |
| 8 | Reserva Natural de la Sociedad Civil Corozito | 67,4 | 0 |
| 9 | Reserva Natural de la Sociedad Civil El Tigrillo | 23,5 | 220 |
| 10 | Reserva Natural de la Sociedad Civil Palmarito Casanare | 54,5 | 0 |

El filtro se comprobó con la hora de las 20:00 UTC del 12 de diciembre de 2026, que cargó la tarea programada. La consulta seleccionó 4.841 registros, el mismo número que `descargas_area` de esa hora en `glm_horas`. Tampoco hubo descargas a 10 km; las más cercanas quedaron a 15,2 km de la Reserva El Tigrillo, a 22,3 km de la línea de 115 kV y a 34,8 km de la Ruta Nacional 40, con 47, 47 y 38 descargas a 50 km de cada una. Las distancias y los conteos distintos de los del 5 de octubre muestran que la consulta separa las horas.

Estas cifras se verificaron el 12 de diciembre de 2026 a las 23:42 UTC. En ese momento `glm_flashes` tenía 84.943 registros, hasta la hora de las 22:00 UTC de ese día. La consulta anterior, sin filtro de hora, también daba cero en las 10 geometrías con esos registros, pero ese resultado puede cambiar a medida que la tarea programada agregue horas; por eso la consulta trabaja con una hora definida.

### Mapa de las descargas

El script `etl/mapa_rayos.py` genera `etl/mapa_rayos.png`, un mapa con tres paneles:

| Panel | Contenido |
| --- | --- |
| Mapa de densidad | Descargas por celda hexagonal, en escala logarítmica, sobre los límites de países y departamentos, con el área de consulta punteada. |
| Acercamiento a Bogotá | Descargas alrededor de la Plaza de Bolívar, con anillos de 5 y 10 km y su conteo. Las distancias se calculan en EPSG:9377. |
| Descargas por minuto | Conteo por minuto en toda el área de consulta y a 10 km de la Plaza de Bolívar. Solo cuenta las descargas dentro de la hora, sin las 8 de las 19:59:59. |

![Mapa de las descargas eléctricas detectadas por el sensor GLM](etl/mapa_rayos.png)

Se ejecuta en el **equipo local**, con las dependencias de la Parte 3, el túnel abierto y `PGPASSWORD` definida, como en los pasos 2 y 3 de la Parte 3. Igual que `analisis/conexion.py`, el script usa `localhost`, `5432`, `geo` y `geo` si no se definen `PGHOST`, `PGPORT`, `PGDATABASE` y `PGUSER`. Selecciona las descargas por los archivos de la hora, el mismo criterio del ETL:

```bash
pip install -r analisis/requirements.txt
python etl/mapa_rayos.py --fecha 2026-10-05 --hora 20
```

El script también acepta una exportación de `glm_flashes` en CSV con `--csv`, sin conexión a la base. El mapa incluido se generó así, a partir de la exportación de la tabla después de las dos corridas. La exportación se genera en la **VM** y se copia al equipo local:

```bash
cd ~/prueba-geo
docker compose exec -T db psql -U geo -d geo -c "\copy (SELECT archivo, flash_id, fecha_hora, energia_j, area_m2, calidad, ST_X(geom) AS lon, ST_Y(geom) AS lat FROM glm_flashes WHERE archivo LIKE 'OR_GLM-L2-LCFA_G19_s202627820%') TO STDOUT CSV HEADER" > ~/glm.csv
```

```bash
scp -i ~/.ssh/prueba-geo.pem ubuntu@<IP>:~/glm.csv .
python etl/mapa_rayos.py --fecha 2026-10-05 --hora 20 --csv glm.csv
```

El patrón `s202627820` corresponde al año 2026, el día 278 del año (5 de octubre) y la hora 20 UTC. Al terminar, el script informa los conteos que muestra:

| Resultado | Valor |
| --- | --- |
| Descargas en la tabla para la hora | 27.881 |
| Descargas dentro de la hora | 27.873 |
| Descargas a 5 km de la Plaza de Bolívar | 28 |
| Descargas a 10 km de la Plaza de Bolívar | 107 |
| Minuto con más descargas en el área de consulta | 20:44 UTC, con 571 |

La coordenada de la Plaza de Bolívar (4,5982 N; 74,0760 O) se tomó de OpenStreetMap.

Los límites están en `etl/limites.gpkg`, recortados a la región del mapa para que el script no dependa de descargas:

| Capa | Fuente | Preparación |
| --- | --- | --- |
| `paises` | Natural Earth 5.1.1, `ne_50m_admin_0_countries` (dominio público). | Recorte a la región del mapa. |
| `departamentos` | Natural Earth 5.1.1, `ne_10m_admin_1_states_provinces` (dominio público). | Departamentos de Colombia, simplificados con una tolerancia de 0,005°. |
| `bogota_igac` | IGAC, Cartografía Temática Municipal 2024, capa de municipios, código `11001`. | Simplificada con una tolerancia de 20 m en EPSG:9377. |

El límite de Bogotá viene del IGAC porque el de Natural Earth está generalizado para escala 1:10.000.000, con vértices separados por una mediana de 1,8 km, y deforma el acercamiento.

### Mapa en 3D

El script `etl/mapa_rayos_3d.py` genera `etl/mapa_rayos_3d.html`, una página interactiva en la que las descargas de la hora se agrupan en hexágonos. Cada hexágono tiene un radio de 10 km, medido desde el centro hasta sus vértices en EPSG:9377. Cuantas más descargas eléctricas se registran, mayor es la altura y más intenso el color. Ambas representaciones utilizan una escala de raíz cuadrada. Debajo de las columnas se muestra el sombreado del relieve.

Los hexágonos de ambos mapas no coinciden porque se construyen en sistemas de coordenadas diferentes. El mapa estático utiliza grados de longitud y latitud, con 95 hexágonos a lo ancho del área de consulta y una escala de color logarítmica. En cambio, el mapa 3D los genera en metros (EPSG:9377), manteniendo un tamaño uniforme en la proyección. Por esta razón, los conteos por hexágono no son directamente comparables entre ambos mapas.

Lee los datos igual que `etl/mapa_rayos.py`, de la base de datos o de la exportación en CSV, y se ejecuta en el **equipo local**:

```bash
python etl/mapa_rayos_3d.py --fecha 2026-10-05 --hora 20 --csv glm.csv
```

Para la hora del 5 de octubre informa 27.881 descargas en 1.016 hexágonos, con 812 en el más activo. El script comprueba que la suma de los hexágonos sea igual al número de descargas.

De las 27.881 descargas eléctricas registradas dentro del área de consulta, 20.976 (75,2 %) se localizaron en el territorio continental e insular de Colombia. Para obtener este resultado, se unieron los límites departamentales de Natural Earth, incluidos San Andrés y Providencia, y se identificaron las descargas ubicadas dentro del polígono resultante. Debido a la escala de la cartografía utilizada (1:10.000.000), el conteo es aproximado en las zonas fronterizas y costeras.

La página se abre en el navegador y necesita conexión a internet: carga deck.gl y MapLibre desde unpkg, el mapa base oscuro de CARTO y los mosaicos de elevación de AWS Terrain Tiles para el sombreado, sin llaves de acceso. Se gira con clic derecho y arrastrar, y el panel permite cambiar entre la vista inclinada y la vista desde arriba, y entre dos rampas de color (cálida o azul) con el botón «Paleta».

## Solución de errores frecuentes

| Síntoma | Causa probable | Solución |
| --- | --- | --- |
| SSH responde `UNPROTECTED PRIVATE KEY FILE` o `Permission denied (publickey)` | Otros usuarios pueden leer la llave, o se usa una llave distinta | Restringir la llave con `chmod 400 ~/.ssh/prueba-geo.pem` (en Windows lo hace `crear_vm.sh` con `icacls`) y comprobar la ruta en `-i`. |
| `scp` o `ssh` responde `Connection refused` justo después de crear la VM | La máquina virtual todavía está arrancando | Esperar un minuto y repetir el comando. |
| SSH se queda esperando hasta agotar el tiempo | Cambió la IP del equipo local, o la VM se reinició con otra IP pública | Ejecutar de nuevo `infra/crear_vm.sh`, que autoriza la IP actual y muestra la IP de la VM. |
| `permission denied` al usar `docker` sin `sudo` | La sesión SSH se abrió antes de agregar el usuario al grupo `docker` | Cerrar la sesión SSH y volver a conectarse. |
| `bind: Address already in use` al abrir un túnel | El puerto local ya está ocupado, por otro túnel o por un PostgreSQL local | Cerrar el otro túnel, o usar otro puerto local (por ejemplo `-L 15432:127.0.0.1:5432`) y definir `export PGPORT=15432`. |
| `pip install` falla con `No matching distribution found` | La versión de Python es anterior a 3.12, que exige `rasterio==1.5.0`. El mismo mensaje aparece si `pip` no puede conectarse a PyPI | Comprobar la versión con `python --version`. Si es anterior a 3.12, instalar una versión más reciente y crear de nuevo el entorno virtual; si no, revisar la conexión a internet o el proxy. |
| `Connection refused` en el puerto 5432 al ejecutar `resultados.py` o `mapa_rayos.py` | El túnel SSH no está abierto | Abrir el túnel al puerto 5432 como en el paso 2 de la Parte 3. |
| `password authentication failed` en `resultados.py` o `mapa_rayos.py` | Falta `PGPASSWORD`, `PGUSER` apunta a otro usuario, o el túnel está cerrado y en el puerto 5432 responde un PostgreSQL instalado en el equipo local | Definir `PGPASSWORD` como en el paso 3 de la Parte 3 y comprobar que el túnel esté abierto. Si hay un PostgreSQL local en el puerto 5432, usar otro puerto para el túnel, como se indica en la fila de `bind: Address already in use`. |
| `mapa_amenaza.py` falla con `proj.db ... contains DATABASE.LAYOUT.VERSION.MINOR` | La variable `PROJ_LIB` apunta a la base de PROJ de otra instalación (por ejemplo, la de PostgreSQL en Windows, que la define para todo el sistema) | Antes de ejecutar el script, definir `PROJ_DATA` con la carpeta `proj_data` del paquete `rasterio` instalado: `export PROJ_DATA="$(python -c 'import os, rasterio; print(os.path.join(os.path.dirname(rasterio.__file__), "proj_data"))')"`. PROJ lee `PROJ_DATA` antes que `PROJ_LIB`. |
| Un cambio en `sql/` no se refleja en la base de datos | Los scripts de `sql/` solo se ejecutan cuando el volumen está vacío | Ejecutar el script a mano con `docker compose exec -T db psql -U geo -d geo < sql/<archivo>.sql`. |
