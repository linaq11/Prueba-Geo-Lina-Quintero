#!/bin/bash
# Crea el usuario de solo lectura con el que pg_tileserv se conecta a la base.
# pg_tileserv publica todas las tablas con geometría que su usuario puede leer.
# Con el usuario de la base publicaría también glm_flashes y las particiones
# internas de TimescaleDB; este usuario solo puede leer las dos tablas de la Parte 3.
#
# Se ejecuta al inicializar la base de datos por primera vez. En una base existente
# se puede ejecutar a mano; si el usuario ya existe, no lo vuelve a crear.
set -e
: "${TILES_PASSWORD:?falta definir TILES_PASSWORD en el archivo .env}"

psql -v ON_ERROR_STOP=1 -v clave="$TILES_PASSWORD" \
     --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
SELECT format('CREATE ROLE teselas LOGIN PASSWORD %L', :'clave')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'teselas') \gexec

GRANT SELECT ON geometrias_referencia, focos_calor TO teselas;
SQL
