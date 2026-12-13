# Parte 1. Creación y configuración de la máquina virtual en AWS

Para ejecutar la Parte 2 de la prueba, se configuró una máquina virtual (VM) en Amazon Web Services (AWS). El proceso se automatizó mediante dos scripts que permiten reproducir la configuración y reutilizar los recursos existentes.

| Script | Dónde se ejecuta | Función |
| --- | --- | --- |
| `crear_vm.sh` | Equipo local, con AWS CLI v2 | Crea la máquina virtual, la llave de acceso y las reglas de seguridad. |
| `setup.sh` | Máquina virtual, con permisos de administrador | Instala Docker y Docker Compose, configura los permisos de usuario y habilita memoria adicional en disco. |

## 1. Requisitos previos

Antes de crear la máquina virtual, se configuró una alerta de presupuesto mensual de USD 5 en AWS Budgets, con notificación por correo electrónico para hacer seguimiento al consumo. En la consola de AWS: **Billing and Cost Management > Budgets > Create budget**, plantilla **Monthly cost budget**, monto USD 5 y el correo que recibirá los avisos.

También se configuró AWS CLI v2, la herramienta que permite administrar los recursos de AWS desde la terminal, y se verificó el acceso a la cuenta desde el **equipo local**. `aws login` abre el navegador para iniciar sesión con la cuenta de la consola; funciona con la versión 2.43.7 del CLI. Si una versión anterior no reconoce el comando, se puede usar `aws configure sso --profile keraunos` o `aws configure --profile keraunos` con llaves de acceso.

```bash
aws configure set region us-east-1 --profile keraunos
aws login --region us-east-1 --profile keraunos
aws sts get-caller-identity --profile keraunos
```

## 2. Creación de la máquina virtual

Desde la carpeta principal del repositorio, se ejecuta el siguiente comando:

```bash
PERFIL=keraunos bash infra/crear_vm.sh
```

El script identifica automáticamente la dirección IP pública del equipo mediante `https://checkip.amazonaws.com`, configura los permisos de acceso y, al finalizar, muestra el comando para conectarse a la máquina virtual.

### Configuración de la máquina virtual

| Recurso | Configuración |
| --- | --- |
| Región | `us-east-1` (Norte de Virginia) |
| Sistema operativo | Ubuntu Server 24.04 LTS |
| Tipo de instancia | `t3.small`, con 2 procesadores virtuales y 2 GB de RAM, elegible para la capa gratuita |
| Almacenamiento | Disco de 20 GB de tipo gp3, que se elimina al terminar la instancia. |
| Consumo de CPU | Modo `standard`, que limita el rendimiento al agotar los créditos disponibles para evitar cargos adicionales por CPU. |
| Protección de metadatos | IMDSv2 obligatorio (`HttpTokens=required`). |
| Llave de acceso SSH | Tipo `ed25519`, almacenada en `~/.ssh/prueba-geo.pem`, fuera del repositorio. |

El script obtiene la imagen oficial más reciente de Ubuntu Server 24.04 LTS publicada por Canonical a través de AWS Systems Manager (SSM).

```text
/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id
```

Los valores predeterminados se pueden modificar mediante las variables `PERFIL`, `REGION`, `NOMBRE`, `TIPO`, `DISCO_GB` y `LLAVE`.

### Seguridad y acceso

El grupo de seguridad `prueba-geo-sg` permite únicamente la conexión remota desde la dirección IP pública del equipo autorizado.

| Puerto | Acceso permitido | Finalidad |
| --- | --- | --- |
| 22/TCP | IP pública del equipo (`/32`) | Conexión remota mediante SSH y llave privada. |

La base de datos PostgreSQL (puerto 5432) y los servicios web de la Parte 2 permanecen cerrados al acceso público. Para utilizar pgAdmin y los demás servicios web, se establece un túnel SSH que permite acceder a ellos de forma remota mediante la conexión segura existente.

Si cambia la dirección IP del equipo, es necesario ejecutar nuevamente `crear_vm.sh` para autorizar la nueva dirección y eliminar la anterior con el siguiente comando:

```bash
aws ec2 revoke-security-group-ingress --profile keraunos --region us-east-1 \
  --group-name prueba-geo-sg --protocol tcp --port 22 --cidr <IP_VIEJA>/32
```

## 3. Preparación del entorno de trabajo

Una vez creada la máquina virtual, se copia y ejecuta el script `setup.sh`. Para ello, se reemplaza `<IP>` por la dirección pública de la máquina virtual que proporcionó el script anterior.

En el **equipo local**, se copia el script y se abre la conexión:

```bash
scp -i ~/.ssh/prueba-geo.pem infra/setup.sh ubuntu@<IP>:~/
ssh -i ~/.ssh/prueba-geo.pem ubuntu@<IP>
```

La primera conexión pregunta si se confía en la huella del servidor; se responde `yes`. Si la conexión falla, ver [Solución de errores frecuentes](../README.md#solución-de-errores-frecuentes).

En la **VM**, se ejecuta el script y se cierra la sesión:

```bash
sudo bash setup.sh
exit
```

El script realiza cuatro tareas:

1. **Espera a que finalice la configuración inicial de Ubuntu** para evitar conflictos durante la instalación de programas.
2. **Instala Docker y Docker Compose** desde el repositorio oficial. Estas herramientas permiten ejecutar los servicios de la Parte 2 en contenedores.
3. **Configura los permisos del usuario `ubuntu`** para ejecutar Docker sin escribir `sudo` en cada comando. El grupo `docker` otorga privilegios equivalentes a los de un administrador.
4. **Habilita 2 GB de memoria de intercambio (*swap*)** para que el sistema pueda utilizar parte del disco cuando la memoria RAM sea insuficiente. Esta configuración se conserva después de reiniciar la máquina.

Para aplicar los nuevos permisos de Docker, es necesario cerrar la sesión y volver a conectarse.

## 4. Verificación de la instalación

Para comprobar el funcionamiento de Docker y consultar la memoria disponible, se vuelve a conectar desde el **equipo local**:

```bash
ssh -i ~/.ssh/prueba-geo.pem ubuntu@<IP>
```

Y en la **VM** se ejecuta lo siguiente; `exit` regresa al equipo local, donde continúa la Parte 2 del README principal:

```bash
docker run --rm hello-world
free -h
exit
```

La prueba `hello-world` permite comprobar que Docker puede descargar y ejecutar un contenedor sin permisos adicionales.

### Resultados obtenidos el 12 de diciembre de 2026

| Comprobación | Resultado |
| --- | --- |
| Sistema operativo | Ubuntu 24.04.5 LTS |
| Versión de Docker | 29.10.2 |
| Versión de Docker Compose | v5.8.1 |
| Ejecución de Docker sin `sudo` | Correcta (`Hello from Docker!`) |
| Permisos del usuario `ubuntu` | Pertenece al grupo `docker` |
| Memoria de intercambio | 2 GB en `/swapfile` |
| Persistencia de la memoria de intercambio | Configurada en `/etc/fstab` mediante `/swapfile none swap sw 0 0` |

## 5. Control de costos y apagado

Para reducir los costos, la máquina virtual se detiene al finalizar cada sesión de trabajo. Mientras permanece detenida, se mantiene el cobro por almacenamiento del disco.

**Detener la máquina virtual**

```bash
aws ec2 stop-instances --profile keraunos --region us-east-1 --instance-ids <ID>
```

**Iniciar la máquina virtual**

```bash
aws ec2 start-instances --profile keraunos --region us-east-1 --instance-ids <ID>
```

En ambos comandos, se reemplaza `<ID>` por el identificador de la instancia.

Al volver a iniciar la máquina, AWS le asigna una nueva dirección IP pública. Esta se puede consultar con el siguiente comando:

```bash
aws ec2 describe-instances --profile keraunos --region us-east-1 \
  --filters Name=tag:Name,Values=prueba-geo Name=instance-state-name,Values=pending,running,stopping,stopped \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text
```
