#!/usr/bin/env bash
# Crea y configura una máquina virtual en AWS para la Parte 1 de la prueba.
# Genera la llave SSH, configura el acceso desde la IP del equipo local
# y crea la instancia EC2. Si los recursos ya existen, los reutiliza.
#
# Requisito: AWS CLI v2 con una sesión iniciada.
# Uso: PERFIL=keraunos bash infra/crear_vm.sh
# Compatible con Linux, macOS y Git Bash en Windows.

set -euo pipefail

# Evita que Git Bash interprete las rutas de AWS como rutas de Windows.
export MSYS_NO_PATHCONV=1

# Configuración predeterminada de la máquina virtual.
AWS="${AWS:-aws}"
PERFIL="${PERFIL:-keraunos}"
REGION="${REGION:-us-east-1}"
NOMBRE="${NOMBRE:-prueba-geo}"
TIPO="${TIPO:-t3.small}"
DISCO_GB="${DISCO_GB:-20}"
LLAVE="${LLAVE:-$HOME/.ssh/${NOMBRE}.pem}"

# Ejecuta los comandos de AWS con el perfil y la región seleccionados.
# Elimina los caracteres adicionales de los saltos de línea de Windows.
aws_() { "$AWS" --profile "$PERFIL" --region "$REGION" "$@" | tr -d '\r'; }

# Obtiene la IP pública del equipo para restringir el acceso remoto.
MI_IP="$(curl -fsS https://checkip.amazonaws.com | tr -d '[:space:]')"
echo "IP pública del equipo: ${MI_IP}"

# Consulta la imagen oficial más reciente de Ubuntu 24.04 LTS.
echo "== Selección del sistema operativo"
AMI="$(aws_ ssm get-parameter \
  --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id \
  --query Parameter.Value --output text)"
echo "Identificador de la imagen de Ubuntu: ${AMI}"

# Crea la llave de acceso SSH o reutiliza la existente.
echo "== Configuración de la llave SSH"
if aws_ ec2 describe-key-pairs --key-names "$NOMBRE" >/dev/null 2>&1; then
  [ -f "$LLAVE" ] || { echo "La llave '$NOMBRE' existe en AWS, pero falta el archivo local $LLAVE" >&2; exit 1; }
  echo "Se utilizará la llave existente: $LLAVE"
else
  mkdir -p "$(dirname "$LLAVE")"
  aws_ ec2 create-key-pair --key-name "$NOMBRE" --key-type ed25519 \
    --query KeyMaterial --output text > "$LLAVE"
  chmod 400 "$LLAVE"
  if command -v icacls >/dev/null 2>&1; then
    # En Windows, restringe la lectura de la llave al usuario actual.
    icacls "$(cygpath -w "$LLAVE")" /inheritance:r /grant:r "${USERNAME}:R" >/dev/null
  fi
  echo "Llave creada y guardada en $LLAVE"
fi

# Busca el grupo de seguridad en la red predeterminada de AWS.
# Si no existe, crea uno para la máquina virtual.
echo "== Configuración del grupo de seguridad"
VPC="$(aws_ ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId' --output text)"
SG="$(aws_ ec2 describe-security-groups \
  --filters Name=group-name,Values="${NOMBRE}-sg" Name=vpc-id,Values="$VPC" \
  --query 'SecurityGroups[0].GroupId' --output text)"
if [ "$SG" = "None" ]; then
  SG="$(aws_ ec2 create-security-group --group-name "${NOMBRE}-sg" \
    --description "Prueba geo: solo SSH desde una IP" --vpc-id "$VPC" \
    --query GroupId --output text)"
fi

# Autoriza la conexión SSH por el puerto 22 desde la IP del equipo local.
# PostgreSQL y los servicios web se consultan mediante un túnel SSH,
# sin abrir sus puertos al acceso público.
# Solo se ignora el error de regla duplicada; cualquier otro detiene el script.
if ! ERROR="$(aws_ ec2 authorize-security-group-ingress --group-id "$SG" \
  --ip-permissions "IpProtocol=tcp,FromPort=22,ToPort=22,IpRanges=[{CidrIp=${MI_IP}/32,Description=SSH-admin}]" \
  2>&1 >/dev/null)"; then
  if [[ "$ERROR" == *InvalidPermission.Duplicate* ]]; then
    echo "La regla de acceso SSH para ${MI_IP} ya existe"
  else
    echo "$ERROR" >&2
    exit 1
  fi
fi
echo "Grupo de seguridad: ${SG}"

# Comprueba si ya existe una máquina virtual con el mismo nombre.
echo "== Configuración de la máquina virtual"
ID="$(aws_ ec2 describe-instances \
  --filters Name=tag:Name,Values="$NOMBRE" Name=instance-state-name,Values=pending,running,stopping,stopped \
  --query 'Reservations[0].Instances[0].InstanceId' --output text)"

if [ "$ID" = "None" ]; then
  # El modo standard limita el rendimiento al agotar los créditos de CPU
  # para evitar cargos adicionales por su consumo.
  # IMDSv2 exige un token para consultar los metadatos de la instancia.
  ID="$(aws_ ec2 run-instances \
    --image-id "$AMI" --instance-type "$TIPO" --key-name "$NOMBRE" \
    --security-group-ids "$SG" \
    --block-device-mappings "DeviceName=/dev/sda1,Ebs={VolumeSize=${DISCO_GB},VolumeType=gp3,DeleteOnTermination=true}" \
    --credit-specification CpuCredits=standard \
    --metadata-options HttpTokens=required,HttpEndpoint=enabled \
    --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=${NOMBRE}}]" \
                         "ResourceType=volume,Tags=[{Key=Name,Value=${NOMBRE}}]" \
    --query 'Instances[0].InstanceId' --output text)"
  echo "Instancia creada: ${ID}"
else
  # Reutiliza la instancia según su estado: si se está deteniendo, espera
  # a que termine; si está detenida, la inicia; si ya está encendida, no hace nada.
  ESTADO="$(aws_ ec2 describe-instances --instance-ids "$ID" \
    --query 'Reservations[0].Instances[0].State.Name' --output text)"
  echo "Se utilizará la instancia existente: ${ID} (estado: ${ESTADO})"
  if [ "$ESTADO" = "stopping" ]; then
    aws_ ec2 wait instance-stopped --instance-ids "$ID"
    ESTADO="stopped"
  fi
  if [ "$ESTADO" = "stopped" ]; then
    aws_ ec2 start-instances --instance-ids "$ID" >/dev/null
  fi
fi

# Espera a que la máquina virtual esté en ejecución y obtiene su IP pública.
aws_ ec2 wait instance-running --instance-ids "$ID"
IP="$(aws_ ec2 describe-instances --instance-ids "$ID" \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)"

# Muestra los datos necesarios para establecer la conexión remota.
echo
echo "Instancia en ejecución: ${ID}"
echo "Dirección IP pública: ${IP}"
echo "Comando de conexión: ssh -i \"${LLAVE}\" ubuntu@${IP}"
