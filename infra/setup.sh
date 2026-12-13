#!/usr/bin/env bash
# Prepara una VM Ubuntu 24.04 limpia para la prueba:
#   1. Docker Engine y el plugin de Docker Compose, desde el repositorio oficial de Docker.
#   2. Un usuario que usa Docker sin sudo (por defecto, quien llama con sudo).
#   3. Un archivo swap de 2 GB que sobrevive a los reinicios.
# Se puede volver a correr: si Docker ya está instalado no lo reinstala ni lo actualiza,
# así que no reinicia los contenedores que estén corriendo.
#
# Uso:  sudo bash setup.sh [usuario]

set -euo pipefail
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a

USUARIO="${1:-${SUDO_USER:-ubuntu}}"
SWAP_GB=2
SWAP_BYTES=$((SWAP_GB * 1024 * 1024 * 1024))
APT="apt-get -y -o DPkg::Lock::Timeout=300"

if [ "$(id -u)" -ne 0 ]; then
  echo "Hay que correrlo con sudo: sudo bash setup.sh [usuario]" >&2
  exit 1
fi
if ! id "${USUARIO}" >/dev/null 2>&1; then
  echo "El usuario '${USUARIO}' no existe en esta máquina." >&2
  exit 1
fi

# En una VM recién creada, cloud-init puede seguir instalando paquetes.
cloud-init status --wait >/dev/null 2>&1 || true

if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
  echo "== Docker y Compose ya están instalados; no se tocan"
else
  echo "== Paquetes base"
  ${APT} update
  ${APT} install ca-certificates curl

  echo "== Repositorio oficial de Docker"
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${UBUNTU_CODENAME:-$VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  ${APT} update
  ${APT} install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  systemctl enable --now docker
fi

echo "== Usuario ${USUARIO} en el grupo docker"
usermod -aG docker "${USUARIO}"

echo "== Swap de ${SWAP_GB} GB"
if ! swapon --show=NAME --noheadings | grep -qx '/swapfile'; then
  # Un /swapfile inactivo de otro tamaño (o vacío, de una corrida fallida) se rehace.
  if [ ! -f /swapfile ] || [ "$(stat -c %s /swapfile)" -ne "${SWAP_BYTES}" ]; then
    rm -f /swapfile
    fallocate -l "${SWAP_GB}G" /swapfile
  fi
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
fi
grep -qE '^/swapfile[[:space:]]' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab

echo "== Resultado"
docker --version
docker compose version
free -h
echo "Listo. Cierra la sesión SSH y vuelve a entrar para usar docker sin sudo."
