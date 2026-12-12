# Prueba técnica 1. Entorno de datos geoespaciales en AWS

Este proyecto reúne las herramientas necesarias para almacenar, administrar y analizar datos geoespaciales en AWS. Incluye la configuración de una máquina virtual, una base de datos espacial con PostGIS y una interfaz web de administración con pgAdmin.

Sobre este entorno se desarrollan dos procesos de análisis. El primero clasifica la amenaza de los focos de calor según su distancia a las geometrías de referencia. El segundo extrae, transforma y carga (ETL) los datos de descargas eléctricas detectadas por el sensor GLM del satélite GOES-19.

## Estructura del repositorio

| Ruta | Contenido |
| --- | --- |
| `infra/` | Scripts y documentación para crear y configurar la máquina virtual. |
| `docker-compose.yml` | Configuración de los servicios PostGIS y pgAdmin. |
| `.env.example` | Plantilla de credenciales. Las credenciales reales se almacenan fuera del repositorio. |
| `sql/` | Script de inicialización de PostGIS y creación de las tablas. |
| `pgadmin/servers.json` | Configuración de la conexión entre pgAdmin y PostGIS. |

## Instalación desde cero

La configuración del entorno se realiza en dos etapas.

1. **Creación de la máquina virtual (Parte 1).** Seguir las instrucciones de [`infra/README.md`](infra/README.md) para configurar la alerta de presupuesto, crear la máquina virtual con `infra/crear_vm.sh` y preparar el entorno con `infra/setup.sh`.
2. **Configuración de la base de datos (Parte 2).** Una vez dentro de la máquina virtual, seguir las instrucciones de la siguiente sección.

## Parte 2. Configuración de PostGIS y pgAdmin con Docker Compose

Docker Compose permite configurar y ejecutar ambos servicios desde un único archivo, `docker-compose.yml`. Cada servicio funciona en un contenedor independiente.

### Servicios

| Servicio | Imagen de Docker | Dirección y puerto en la VM | Función |
| --- | --- | --- | --- |
| `db` | `postgis/postgis:17-3.5` | `127.0.0.1:5432` | Almacenamiento y consulta de datos espaciales con PostgreSQL 17 y PostGIS 3.5. |
| `pgadmin` | `dpage/pgadmin4:9.19` | `127.0.0.1:5050` | Administración de la base de datos desde el navegador. |

### 1. Puesta en marcha

Una vez clonado o copiado el repositorio en la carpeta `~/prueba-geo` de la máquina virtual, ejecutar los siguientes comandos:

```bash
cd ~/prueba-geo
cp .env.example .env
sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 16)/" .env
sed -i "s/^PGADMIN_DEFAULT_PASSWORD=.*/PGADMIN_DEFAULT_PASSWORD=$(openssl rand -hex 16)/" .env
chmod 600 .env
docker compose up -d
docker compose ps
```

Estos comandos crean el archivo `.env` a partir de la plantilla, generan una contraseña aleatoria para cada servicio y restringen el acceso al archivo a su propietario. Finalmente, inician los contenedores y muestran su estado.

### 2. Configuración y cumplimiento de los requisitos

#### Gestión de credenciales

Las credenciales de PostgreSQL y pgAdmin se almacenan en el archivo `.env` de la máquina virtual. El repositorio incluye únicamente la plantilla `.env.example` con valores de ejemplo.

#### Almacenamiento persistente

Cada servicio cuenta con un volumen de almacenamiento independiente.

| Volumen | Información almacenada |
| --- | --- |
| `pgdata` | Datos de PostgreSQL y PostGIS. |
| `pgadmin_data` | Configuración de pgAdmin. |

Los volúmenes permiten conservar la información al detener, reiniciar o recrear los contenedores.

**Importante:** el comando `docker compose down -v` elimina los volúmenes y los datos almacenados en ellos.

#### Inicialización de la base de datos

La carpeta `sql/` se vincula al directorio `/docker-entrypoint-initdb.d` del contenedor de PostgreSQL. Cuando la base de datos se inicia por primera vez y el volumen está vacío, se ejecuta automáticamente el archivo `sql/01_extensiones_y_tablas.sql`.

Este script habilita la extensión PostGIS y crea las tres tablas necesarias para las siguientes partes de la prueba.

| Tabla | Contenido | Parte |
| --- | --- | --- |
| `geometrias_referencia` | Líneas, multilíneas y polígonos utilizados para calcular distancias. | 3 |
| `focos_calor` | Ubicación de los focos de calor, distancia a la geometría más cercana y nivel de amenaza. | 3 |
| `glm_flashes` | Ubicación, fecha, hora, energía, área y archivo de origen de las descargas eléctricas. | 4 |

En `glm_flashes`, la restricción `UNIQUE (archivo, flash_id)` impide registrar dos veces una descarga con el mismo identificador y archivo de origen. Esto permite volver a procesar un archivo sin duplicar sus registros cuando se utiliza `ON CONFLICT DO NOTHING`.

#### Verificación automática de los servicios

Docker comprueba periódicamente si PostgreSQL está listo para recibir conexiones mediante el comando `pg_isready`.

Cuando la base de datos responde correctamente, Docker inicia pgAdmin. Esta condición se configura mediante `healthcheck` y `depends_on` con `condition: service_healthy`.

#### Seguridad y acceso remoto

El acceso a los servicios se restringe mediante dos configuraciones complementarias.

- **Docker:** los puertos 5050 y 5432 se vinculan a la dirección local de la máquina virtual (`127.0.0.1`).
- **AWS:** el grupo de seguridad permite conexiones SSH por el puerto 22 únicamente desde la dirección IP autorizada.

De esta manera, el acceso remoto a pgAdmin y PostgreSQL se realiza mediante un túnel SSH, sin necesidad de abrir sus puertos a internet.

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

Para consultar las contraseñas desde otra terminal del equipo local, ejecutar:

```bash
ssh -i ~/.ssh/prueba-geo.pem ubuntu@<IP> "grep PASSWORD ~/prueba-geo/.env"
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

### 5. Verificación del funcionamiento

Las siguientes comprobaciones se realizaron en la máquina virtual el 12 de diciembre de 2026.

| Comprobación | Resultado |
| --- | --- |
| Estado de los servicios | PostgreSQL disponible (`healthy`) y pgAdmin en ejecución. |
| Versión de PostGIS | 3.5.2 |
| Creación automática de tablas | `focos_calor`, `geometrias_referencia` y `glm_flashes`. |
| Puertos habilitados en la máquina virtual | `127.0.0.1:5432` y `127.0.0.1:5050`. |
| Acceso directo desde internet | Puertos 5432 y 5050 cerrados. |
| Acceso mediante túnel SSH | Conexión exitosa a PostGIS y pgAdmin (HTTP 200). |
| Persistencia de los datos | El registro de prueba se conservó después de detener y recrear los contenedores con `docker compose down` y `docker compose up`. |
| Consumo de memoria con ambos servicios activos | 552 MB en uso, de 1,9 GB de memoria total. |
