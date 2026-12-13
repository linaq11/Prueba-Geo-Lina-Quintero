# Imagen de Docker para el proceso ETL de la Parte 4.
# La imagen se construye desde la carpeta principal del repositorio
# para incluir tanto el código de Python como el script SQL.

FROM python:3.12-slim

# Define la carpeta de trabajo dentro del contenedor.
WORKDIR /app

# Instala las dependencias necesarias para ejecutar el ETL.
COPY etl/requirements.txt etl/requirements.txt
RUN pip install --no-cache-dir -r etl/requirements.txt

# Copia el script de procesamiento y el archivo SQL que prepara
# la tabla de descargas eléctricas en PostGIS.
COPY etl/glm_etl.py etl/glm_etl.py
COPY sql/03_glm.sql sql/03_glm.sql

# Crea un usuario sin privilegios de administrador y le asigna
# permisos sobre la carpeta donde se guardan los archivos descargados.
RUN useradd --create-home etl && mkdir /datos && chown etl /datos

USER etl

# Define la carpeta de descarga de los archivos NetCDF.
# Docker Compose la vincula a un volumen de almacenamiento.
ENV GLM_DIR=/datos

# Ejecuta el proceso ETL al iniciar el contenedor.
ENTRYPOINT ["python", "etl/glm_etl.py"]
