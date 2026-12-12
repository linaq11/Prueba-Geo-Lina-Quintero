#!/usr/bin/env bash
# Parte 4. Automatización del proceso ETL de descargas eléctricas.
#
# Este script procesa las horas pendientes de las últimas 24 horas en UTC:
# las que no están registradas en glm_horas y las que quedaron incompletas.
# Así recupera las horas en que la máquina virtual estuvo apagada y las que
# se procesaron antes de que la NOAA publicara todos sus archivos.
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

# Ejecuta el ETL y elimina los archivos NetCDF una vez finalizada la carga.
# Cada hora de observaciones ocupa aproximadamente 70 MB, por lo que
# su eliminación reduce el consumo de almacenamiento en la máquina virtual.
docker compose run --rm etl --pendientes 24 --borrar
