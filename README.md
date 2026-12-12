# Prueba técnica 1: entorno mínimo de datos geoespaciales

Entorno de punta a punta en AWS: una máquina virtual, una base de datos PostGIS con pgAdmin en contenedores, un análisis de amenaza por distancia y un ETL de descargas eléctricas del GLM (GOES-19).

## Estructura del repositorio

| Ruta | Contenido |
| --- | --- |
| `infra/` | Parte 1: scripts y documentación de la máquina virtual |
| `docker-compose.yml` | Parte 2: servicios PostGIS y pgAdmin |
| `.env.example` | Plantilla de credenciales; el `.env` real no se versiona |
| `sql/` | Script que crea PostGIS y las tablas al iniciar la base por primera vez |
| `pgadmin/servers.json` | Conexión a PostGIS precargada en pgAdmin |

## Despliegue desde cero

1. **Máquina virtual (Parte 1).** Seguir [`infra/README.md`](infra/README.md): alerta de presupuesto, creación de la VM con `infra/crear_vm.sh` y preparación con `infra/setup.sh`.
2. **Servicios en contenedores (Parte 2).** Seguir la sección siguiente, dentro de la VM.

## Parte 2. Despliegue con Docker Compose

### Servicios

| Servicio | Imagen | Puerto en la VM | Función |
| --- | --- | --- | --- |
| `db` | `postgis/postgis:17-3.5` | `127.0.0.1:5432` | Base de datos PostgreSQL 17 con PostGIS 3.5 |
| `pgadmin` | `dpage/pgadmin4:9.19` | `127.0.0.1:5050` | Administración de la base de datos desde el navegador |

### Puesta en marcha

Dentro de la VM, con el repositorio clonado (o copiado con `scp`) en `~/prueba-geo`:

```bash
cd ~/prueba-geo
cp .env.example .env
sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 16)/" .env
sed -i "s/^PGADMIN_DEFAULT_PASSWORD=.*/PGADMIN_DEFAULT_PASSWORD=$(openssl rand -hex 16)/" .env
chmod 600 .env
docker compose up -d
docker compose ps
```

Las dos líneas `sed` reemplazan las claves de ejemplo por claves aleatorias. El archivo `.env` queda solo en la VM y únicamente su dueño puede leerlo.

### Cómo cumple cada requisito

1. **Credenciales.** Los dos servicios leen usuario, base de datos y claves de `.env`. En el repositorio solo está `.env.example`, con valores de ejemplo.
2. **Volumen con nombre.** Los datos de PostgreSQL viven en el volumen `pgdata` y la configuración de pgAdmin en `pgadmin_data`, de modo que se conservan al reiniciar o recrear los contenedores. Solo `docker compose down -v` los borra.
3. **Script inicial.** La carpeta `sql/` se monta en `/docker-entrypoint-initdb.d`. La primera vez que arranca la base, con el volumen vacío, `sql/01_extensiones_y_tablas.sql` crea la extensión `postgis` y las tablas `geometrias_referencia`, `focos_calor` y `glm_flashes`. La restricción `UNIQUE (archivo, flash_id)` de `glm_flashes` evita registros duplicados en el ETL de la Parte 4.
4. **Healthcheck.** El servicio `db` se considera sano cuando `pg_isready` responde, y `pgadmin` espera esa condición (`depends_on` con `condition: service_healthy`).
5. **pgAdmin sin exposición a internet.** Se combinan dos barreras:
   - Los puertos 5050 y 5432 se publican solo en `127.0.0.1` de la VM, así que no escuchan en la interfaz de red pública.
   - El grupo de seguridad de AWS solo permite el puerto 22, y únicamente desde la IP autorizada.

### Acceso a pgAdmin por túnel SSH

Desde el equipo local se abre un túnel que lleva el puerto 5050 local al 5050 de la VM. La ventana debe quedar abierta mientras se usa pgAdmin:

```bash
ssh -i ~/.ssh/prueba-geo.pem -N -L 5050:127.0.0.1:5050 ubuntu@<IP>
```

Con el túnel abierto:

1. Abrir `http://localhost:5050` en el navegador.
2. Entrar con `PGADMIN_DEFAULT_EMAIL` y `PGADMIN_DEFAULT_PASSWORD` del `.env` de la VM.
3. El servidor **prueba-geo** ya aparece configurado. Al abrirlo, pgAdmin pide la clave `POSTGRES_PASSWORD`.

Las claves se consultan desde el equipo local sin entrar a la VM:

```bash
ssh -i ~/.ssh/prueba-geo.pem ubuntu@<IP> "grep PASSWORD ~/prueba-geo/.env"
```

Para conectarse a PostGIS desde QGIS o Python en el equipo local se usa el mismo mecanismo con el puerto 5432 (`-L 5432:127.0.0.1:5432`) y se apunta la conexión a `localhost:5432`.

`pgadmin/servers.json` asume el usuario y la base `geo` de `.env.example`. Si se cambian en `.env`, hay que cambiarlos también ahí.

### Verificación

Resultados en la VM de la prueba, el 12 de diciembre de 2026:

| Comprobación | Resultado |
| --- | --- |
| Estado de los servicios | `db` sano (*healthy*); `pgadmin` en ejecución |
| Versión de PostGIS | 3.5.2 |
| Tablas creadas por `sql/` | `focos_calor`, `geometrias_referencia`, `glm_flashes` |
| Puertos en escucha en la VM | `127.0.0.1:5432` y `127.0.0.1:5050` |
| Puertos 5432 y 5050 desde internet | Cerrados |
| pgAdmin y PostGIS por túnel SSH | Responden (pgAdmin, HTTP 200) |
| Persistencia del volumen | Una fila insertada sigue ahí después de `docker compose down` y `up` |
| Memoria con el stack en marcha | 552 MB usados de 1,9 GB |
