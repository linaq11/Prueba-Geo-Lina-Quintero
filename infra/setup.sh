#!/usr/bin/env bash
# Prepara una máquina virtual con Ubuntu 24.04 para la Parte 2 de la prueba.
# Instala Docker y Docker Compose, configura los permisos del usuario
# y habilita 2 GB de memoria de intercambio (swap).
#
# Si Docker y Compose ya están instalados, conserva las versiones existentes.
#
# Uso: sudo bash setup.sh [usuario]

set -euo pipefail

# Configura la instalación de paquetes sin intervención del usuario.
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a

# Usuario, tamaño de la memoria de intercambio y opciones de instalación.
USUARIO="${1:-${SUDO_USER:-ubuntu}}"
SWAP_GB=2
SWAP_BYTES=$((SWAP_GB * 1024 * 1024 * 1024))
APT="apt-get -y -o DPkg::Lock::Timeout=300"

# Comprueba que el script tenga permisos de administrador
# y que el usuario indicado exista en la máquina virtual.
if [ "$(id -u)" -ne 0 ]; then
  echo "Se requieren permisos de administrador. Ejecuta sudo bash setup.sh [usuario]" >&2
  exit 1
fi
if ! id "${USUARIO}" >/dev/null 2>&1; then
  echo "El usuario '${USUARIO}' no existe en esta máquina." >&2
  exit 1
fi

# Espera a que termine la configuración inicial de Ubuntu
# para evitar conflictos durante la instalación de paquetes.
cloud-init status --wait >/dev/null 2>&1 || true

# Comprueba si Docker y Docker Compose ya están instalados.
if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
  echo "== Docker y Docker Compose ya están instalados. Se conservan las versiones actuales."
else
  echo "== Instalación de los paquetes necesarios"
  ${APT} update
  ${APT} install ca-certificates curl

  # Agrega el repositorio oficial de Docker y su clave de verificación.
  echo "== Configuración del repositorio oficial de Docker"
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${UBUNTU_CODENAME:-$VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list

  # Instala Docker y sus componentes, y habilita el inicio automático.
  ${APT} update
  ${APT} install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  systemctl enable --now docker
fi

# Permite que el usuario ejecute Docker sin utilizar sudo.
# El grupo docker otorga privilegios equivalentes a los de un administrador.
echo "== Configuración de los permisos del usuario ${USUARIO}"
usermod -aG docker "${USUARIO}"

# Reserva espacio en disco para utilizarlo cuando la memoria RAM
# sea insuficiente.
echo "== Configuración de ${SWAP_GB} GB de memoria de intercambio"
if ! swapon --show=NAME --noheadings | grep -qx '/swapfile'; then

  # Crea el archivo de intercambio si no existe o si su tamaño
  # es diferente al configurado.
  if [ ! -f /swapfile ] || [ "$(stat -c %s /swapfile)" -ne "${SWAP_BYTES}" ]; then
    rm -f /swapfile
    fallocate -l "${SWAP_GB}G" /swapfile
  fi

  # Restringe el acceso al archivo y activa la memoria de intercambio.
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
fi

# Registra el archivo para que se active al reiniciar la máquina virtual.
grep -qE '^/swapfile[[:space:]]' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab

# Muestra las versiones instaladas y la memoria disponible.
echo "== Verificación de la instalación"
docker --version
docker compose version
free -h

echo "Configuración finalizada. Cierra la sesión SSH y vuelve a conectarte para usar Docker sin sudo."
