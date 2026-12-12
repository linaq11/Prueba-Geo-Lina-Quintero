#!/usr/bin/env bash
# Parte 4. Automatización del proceso ETL de descargas eléctricas.
#
# Este script procesa los datos correspondientes a la hora anterior en UTC.
# Se programa mediante cron para ejecutarse en el minuto 10 de cada hora,
# dejando un margen de tiempo para la publicación de los archivos de la NOAA.
#
# Para configurar la ejecución automática, abrir el editor de tareas
# programadas con el siguiente comando:
#
#   crontab -e
#
# Agregar la siguiente línea para ejecutar el script cada hora y guardar
# los mensajes y errores en el archivo glm_cron.log:
#
#   10 * * * * bash /home/ubuntu/prueba-geo/infra/cron_glm.sh >> /home/ubuntu/glm_cron.log 2>&1

set -euo pipefail

# Accede a la carpeta principal del repositorio, donde se encuentra
# el archivo docker-compose.yml.
cd "$(dirname "$0")/.."

# Obtiene la fecha y la hora del periodo anterior en UTC.
# El cálculo también contempla los cambios de día, mes y año.
FECHA="$(date -u -d '1 hour ago' +%F)"
HORA="$(date -u -d '1 hour ago' +%H)"

# Ejecuta el ETL y elimina los archivos NetCDF una vez finalizada la carga.
# Cada hora de observaciones ocupa aproximadamente 70 MB, por lo que
# su eliminación reduce el consumo de almacenamiento en la máquina virtual.
docker compose run --rm etl --fecha "$FECHA" --hora "$HORA" --borrar
