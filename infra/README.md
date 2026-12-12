# Parte 1: máquina virtual en AWS

Dos scripts dejan la VM lista para la Parte 2:

| Script | Dónde se corre | Qué hace |
| --- | --- | --- |
| `crear_vm.sh` | En el equipo local, con el AWS CLI v2 | Crea la llave SSH, el grupo de seguridad y la instancia EC2 |
| `setup.sh` | Dentro de la VM, con `sudo` | Instala Docker y Compose, habilita Docker sin `sudo` y crea el swap |

Los dos se pueden volver a correr: reutilizan lo que ya existe.

## 0. Antes de lanzar nada

1. Alerta de presupuesto de USD 5 en AWS Budgets: plantilla *Presupuesto de costos mensual*, monto 5, alerta por correo.
2. AWS CLI v2 con sesión iniciada en el perfil que se vaya a usar:

```bash
aws configure set region us-east-1 --profile keraunos
aws login --region us-east-1 --profile keraunos
aws sts get-caller-identity --profile keraunos
```

## 1. Crear la infraestructura

```bash
PERFIL=keraunos bash infra/crear_vm.sh
```

El script toma la IP pública del equipo desde `https://checkip.amazonaws.com` y al final imprime el comando de conexión. Las variables `PERFIL`, `REGION`, `NOMBRE`, `TIPO`, `DISCO_GB` y `LLAVE` cambian los valores por defecto.

| Recurso | Configuración |
| --- | --- |
| Región | `us-east-1` |
| Imagen | Ubuntu Server 24.04 LTS, la vigente que Canonical publica en SSM (`/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id`) |
| Tipo | `t3.small` (2 vCPU, 2 GB de RAM), elegible para la capa gratuita |
| Disco | 20 GB gp3, se borra al terminar la instancia |
| Créditos de CPU | `standard`: al agotarlos la CPU se limita en vez de facturar créditos extra |
| Metadatos | IMDSv2 obligatorio (`HttpTokens=required`) |
| Llave SSH | `ed25519`, guardada en `~/.ssh/prueba-geo.pem`, fuera del repositorio |

### Grupo de seguridad `prueba-geo-sg`

| Puerto | Origen | Motivo |
| --- | --- | --- |
| 22/tcp | IP pública del equipo, `/32` | Administración por SSH con llave |

No hay ninguna otra regla de entrada. El 5432 de PostgreSQL no se abre, y tampoco puertos web: pgAdmin y cualquier servicio web de la Parte 2 se usan por túnel SSH.

Si la IP del equipo cambia, SSH deja de responder. Se agrega la IP nueva volviendo a correr `crear_vm.sh`, y la regla vieja se borra con:

```bash
aws ec2 revoke-security-group-ingress --profile keraunos --region us-east-1 \
  --group-name prueba-geo-sg --protocol tcp --port 22 --cidr <IP_VIEJA>/32
```

## 2. Preparar la VM

Desde la raíz del repositorio, con la IP que imprimió `crear_vm.sh`:

```bash
scp -i ~/.ssh/prueba-geo.pem infra/setup.sh ubuntu@<IP>:~/
ssh -i ~/.ssh/prueba-geo.pem ubuntu@<IP>
sudo bash setup.sh
exit
```

`setup.sh` hace lo siguiente:

1. Espera a que cloud-init termine, para no chocar con el bloqueo de `apt` en una VM recién creada.
2. Instala `docker-ce`, `docker-ce-cli`, `containerd.io`, `docker-buildx-plugin` y `docker-compose-plugin` desde el repositorio oficial de Docker.
3. Agrega al usuario que lo llamó (`ubuntu`) al grupo `docker`. Pertenecer a ese grupo equivale a tener permisos de root sobre la máquina.
4. Crea `/swapfile` de 2 GB y lo registra en `/etc/fstab` para que sobreviva a los reinicios.

Hay que salir y volver a entrar por SSH para que el grupo `docker` se active.

## 3. Verificación

```bash
ssh -i ~/.ssh/prueba-geo.pem ubuntu@<IP>
docker run --rm hello-world
free -h
```

Resultado en la VM de la prueba (2026-12-12):

| Comprobación | Resultado |
| --- | --- |
| Sistema | Ubuntu 24.04.5 LTS |
| `docker --version` | 29.10.2 |
| `docker compose version` | v5.8.1 |
| `docker run --rm hello-world` sin `sudo` | "Hello from Docker!" |
| Grupos del usuario `ubuntu` | incluye `docker` |
| `swapon --show` | `/swapfile`, 2G |
| `/etc/fstab` | `/swapfile none swap sw 0 0` |

## 4. Costos y apagado

La instancia se detiene al terminar cada sesión de trabajo. Detenida, deja de cobrar CPU y la IP pública, y solo cobra el disco:

```bash
aws ec2 stop-instances  --profile keraunos --region us-east-1 --instance-ids <ID>
aws ec2 start-instances --profile keraunos --region us-east-1 --instance-ids <ID>
```

Al encenderla de nuevo la IP pública cambia. Para consultarla:

```bash
aws ec2 describe-instances --profile keraunos --region us-east-1 \
  --filters Name=tag:Name,Values=prueba-geo \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text
```
