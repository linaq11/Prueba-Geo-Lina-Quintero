#!/usr/bin/env bash
# Crea la infraestructura de la Parte 1 con el AWS CLI v2:
#   llave SSH, grupo de seguridad (solo SSH desde la IP de quien lo corre) e instancia EC2.
# Se puede volver a correr: reutiliza lo que ya exista con el mismo nombre.
#
# Requisito: un perfil del AWS CLI con sesión iniciada (aws login --profile <perfil>).
# Uso:       PERFIL=keraunos bash infra/crear_vm.sh
# Funciona en Linux, macOS y Git Bash de Windows.

set -euo pipefail
export MSYS_NO_PATHCONV=1   # Git Bash: no convertir argumentos tipo /aws/... en rutas de Windows

AWS="${AWS:-aws}"
PERFIL="${PERFIL:-keraunos}"
REGION="${REGION:-us-east-1}"
NOMBRE="${NOMBRE:-prueba-geo}"
TIPO="${TIPO:-t3.small}"
DISCO_GB="${DISCO_GB:-20}"
LLAVE="${LLAVE:-$HOME/.ssh/${NOMBRE}.pem}"

# El AWS CLI de Windows termina las líneas en CRLF; se quita el \r para no ensuciar los IDs.
aws_() { "$AWS" --profile "$PERFIL" --region "$REGION" "$@" | tr -d '\r'; }

MI_IP="$(curl -fsS https://checkip.amazonaws.com | tr -d '[:space:]')"
echo "IP pública de este equipo: ${MI_IP}"

echo "== Imagen: Ubuntu 24.04 LTS vigente, publicada por Canonical en SSM"
AMI="$(aws_ ssm get-parameter \
  --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id \
  --query Parameter.Value --output text)"
echo "AMI: ${AMI}"

echo "== Llave SSH"
if aws_ ec2 describe-key-pairs --key-names "$NOMBRE" >/dev/null 2>&1; then
  [ -f "$LLAVE" ] || { echo "La llave '$NOMBRE' existe en AWS pero falta el archivo $LLAVE" >&2; exit 1; }
  echo "Ya existe; se usa $LLAVE"
else
  mkdir -p "$(dirname "$LLAVE")"
  aws_ ec2 create-key-pair --key-name "$NOMBRE" --key-type ed25519 \
    --query KeyMaterial --output text > "$LLAVE"
  chmod 400 "$LLAVE"
  if command -v icacls >/dev/null 2>&1; then
    # Windows: OpenSSH rechaza la llave si otros usuarios pueden leerla.
    icacls "$(cygpath -w "$LLAVE")" /inheritance:r /grant:r "${USERNAME}:R" >/dev/null
  fi
  echo "Creada en $LLAVE"
fi

echo "== Grupo de seguridad"
VPC="$(aws_ ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId' --output text)"
SG="$(aws_ ec2 describe-security-groups \
  --filters Name=group-name,Values="${NOMBRE}-sg" Name=vpc-id,Values="$VPC" \
  --query 'SecurityGroups[0].GroupId' --output text)"
if [ "$SG" = "None" ]; then
  SG="$(aws_ ec2 create-security-group --group-name "${NOMBRE}-sg" \
    --description "Prueba geo: solo SSH desde una IP" --vpc-id "$VPC" \
    --query GroupId --output text)"
fi
# Solo el puerto 22 y solo desde esta IP. No se abren 5432 ni puertos web:
# pgAdmin y cualquier servicio web se usan por túnel SSH.
aws_ ec2 authorize-security-group-ingress --group-id "$SG" \
  --ip-permissions "IpProtocol=tcp,FromPort=22,ToPort=22,IpRanges=[{CidrIp=${MI_IP}/32,Description=SSH-admin}]" \
  >/dev/null 2>&1 || echo "La regla SSH para ${MI_IP} ya existía"
echo "Grupo: ${SG}"

echo "== Instancia"
ID="$(aws_ ec2 describe-instances \
  --filters Name=tag:Name,Values="$NOMBRE" Name=instance-state-name,Values=pending,running,stopping,stopped \
  --query 'Reservations[0].Instances[0].InstanceId' --output text)"
if [ "$ID" = "None" ]; then
  # CpuCredits=standard: si se agotan los créditos de CPU, la máquina se pone lenta en vez de cobrar extra.
  # HttpTokens=required: obliga a IMDSv2 para el servicio de metadatos.
  ID="$(aws_ ec2 run-instances \
    --image-id "$AMI" --instance-type "$TIPO" --key-name "$NOMBRE" \
    --security-group-ids "$SG" \
    --block-device-mappings "DeviceName=/dev/sda1,Ebs={VolumeSize=${DISCO_GB},VolumeType=gp3,DeleteOnTermination=true}" \
    --credit-specification CpuCredits=standard \
    --metadata-options HttpTokens=required,HttpEndpoint=enabled \
    --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=${NOMBRE}}]" \
                         "ResourceType=volume,Tags=[{Key=Name,Value=${NOMBRE}}]" \
    --query 'Instances[0].InstanceId' --output text)"
  echo "Lanzada: ${ID}"
else
  echo "Ya existe: ${ID}"
  aws_ ec2 start-instances --instance-ids "$ID" >/dev/null
fi
aws_ ec2 wait instance-running --instance-ids "$ID"
IP="$(aws_ ec2 describe-instances --instance-ids "$ID" \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)"

echo
echo "Instancia ${ID} encendida en ${IP}"
echo "Conexión:  ssh -i \"${LLAVE}\" ubuntu@${IP}"
