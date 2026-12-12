# Guía de inicio

Cómo levantar la plataforma en tu computador y correr la demo, paso a paso. Los comandos son para **CMD en Windows**. En Mac, Linux o WSL son los mismos, cambiando `python` por `python3` y `\` por `/` en las rutas.

## Requisitos (se instalan una sola vez)

| Herramienta | Para qué | Cómo instalarla |
| --- | --- | --- |
| Docker Desktop | Corre Ministack, el emulador de AWS | [docker.com/products/docker-desktop](https://www.docker.com/products/docker-desktop/) |
| Terraform 1.5 o superior | Crea la infraestructura | `winget install Hashicorp.Terraform` |
| Python 3.10 o superior | Corre el panel y los scripts de la demo | [python.org/downloads](https://www.python.org/downloads/) |
| Git | Clona el repositorio | `winget install Git.Git` |
| AWS CLI (solo para AWS real) | Configura las credenciales de AWS | `winget install Amazon.AWSCLI` |

Después de instalar, **abre una terminal nueva** y revisa que todo responda:

```
docker --version
terraform -version
python --version
git --version
```

## Paso 1: clonar el repositorio e instalar boto3

```
git clone https://github.com/Coaffy/plataforma-ecommerce-tics400.git
cd plataforma-ecommerce-tics400
pip install boto3
```

`boto3` es la librería de AWS para Python que usan el panel y los scripts de la demo.

## Paso 2: levantar Ministack

Abre Docker Desktop y espera a que diga *Engine running*. Luego, desde la carpeta del repositorio:

```
docker compose up -d --wait
```

Para revisar que quedó arriba:

```
docker ps
```

Tiene que aparecer un contenedor llamado `ministack`. Desde ahora, Ministack responde como AWS en `http://localhost:4566`. Corre dentro de Docker en segundo plano, así que no ocupa ninguna ventana.

La primera vez tarda un poco más, porque descarga la imagen de Ministack (variante `full`, unos 140 MB, que trae DuckDB para emular Athena).

## Paso 3: desplegar la infraestructura con Terraform

```
cd terraform
terraform init
terraform apply
```

- `terraform init` descarga los providers de AWS y de archive, en las versiones fijadas en `.terraform.lock.hcl`. Solo hace falta la primera vez.
- `terraform apply` muestra todo lo que va a crear y pide confirmación: escribe `yes`. Tarda alrededor de un minuto y medio.
- Ministack usa el workspace `default` (el que trae Terraform), con los valores por defecto, que son los mismos de `envs/ministack.tfvars`. AWS real usa otro workspace: ver [Desplegar en AWS real](#desplegar-en-aws-real).

Al terminar imprime los outputs:

```
api_url           = "http://localhost:4566/_aws/execute-api/ecommerce/demo"
api_key           = "clave-tienda-demo-123"
bucket_inventario = "inventario-tiendas"
...
```

Para volver a verlos cuando quieras: `terraform output`.

## Paso 4: abrir el panel de la demo

Desde la carpeta del repositorio:

```
cd demo
python panel.py
```

Se abre `http://localhost:8080` en el navegador. **Deja abierta esa ventana de CMD** mientras uses el panel; se cierra con Ctrl+C.

El panel tiene cinco zonas:

| Zona | Qué muestra |
| --- | --- |
| **Acciones** (izquierda) | Botones para subir el inventario, lanzar cada tipo de pedido, lanzar una carga de 30 pedidos a la vez y enviar stock por API. Debajo, una bitácora con la respuesta de cada acción |
| **Pedidos** (centro) | La lista de pedidos (la tabla operativa). Al hacer clic en uno se ve su avance por los estados y cada paso que ejecutó el coordinador, con los reintentos y los errores |
| **Stock, cola y correos** (derecha) | El stock por producto (disponible, reservado y vendido), los mensajes en la cola y en la DLQ, y los últimos correos al cliente |
| **Consulta analítica · Athena** (abajo) | Con el botón **Consultar en Athena**: pedidos por estado, ingresos, ticket promedio, tiempo de confirmación, unidades por producto y motivos de rechazo. Sale del data lake (no de la tabla `pedidos`), consultado como `rol-analista`. Muestra cuántos archivos hay en el lake, los bytes escaneados y una de las consultas SQL |
| **Costo en AWS real** (al final) | Costo por pedido, mes normal, mes con Cyber y costo de la demo en AWS, más una tabla por servicio. Sale de `scripts/costos.py`, con las mismas cifras que [COSTOS.md](COSTOS.md). No consulta AWS: es una estimación con precios de lista |

El panel se actualiza solo cada segundo y medio. La consulta analítica se corre solo al apretar el botón, porque cada consulta a Athena se cobra.

## La demo desde la terminal (alternativa al panel)

Desde la carpeta `demo`:

| Comando | Qué hace |
| --- | --- |
| `python demo.py salud` | Revisa que Ministack responda y muestra el estado de cada servicio (en AWS: la identidad y la API) |
| `python demo.py inventario` | Sube el CSV a S3 y muestra la tabla de stock resultante |
| `python demo.py pedido ok` | Pedido que se confirma |
| `python demo.py pedido sin-stock` | Se rechaza sin tocar el pago |
| `python demo.py pedido rechazado` | La tarjeta es rechazada y se libera el stock |
| `python demo.py pedido caida` | La pasarela no responde: 3 reintentos y compensación |
| `python demo.py pedido duplicado` | El mismo pedido dos veces: no se duplica |
| `python demo.py stock GORRO-007 10 2` | `PUT /stock/{sku}` con stock físico 10, versión 2 |
| `python demo.py aislamiento` | Con la key de una tienda no se puede crear, leer ni cambiar el stock de otra |
| `python demo.py carga 30` | 30 pedidos concurrentes: cuántos terminan CONFIRMADO o RECHAZADO y con qué motivo |
| `python demo.py correos` | Correos que guardó SES |
| `python demo.py analitica` | Consulta analítica en Athena sobre el data lake, como `rol-analista` |
| `python demo.py todo` | Salud, inventario, los 5 pedidos, stock por API, correos y analítica en orden, con una pausa (Enter) entre pasos |

Los productos del inventario de ejemplo son `POLERA-001`, `ZAPATILLA-042` y `GORRO-007`, todos en versión 1. Un `PUT /stock` necesita una versión mayor para aplicarse. La carga usa un producto aparte, `CALCETIN-100`, que repone por API antes de lanzar los pedidos.

La tienda de cada solicitud sale de la API key. La demo usa la de `tienda-demo` (`clave-tienda-demo-123`); `tienda-norte` (`clave-tienda-norte-456`) solo se usa en `aislamiento`. Las tiendas y sus keys se definen en la variable `tiendas`.

## Ver el backend por dentro (logs)

En otra ventana de CMD:

```
docker logs -f ministack
```

Muestra en vivo cada Lambda que se ejecuta, cada paso del coordinador y los mensajes del código (por ejemplo, *Autorizado pedido…* o *Archivo de inventario recibido…*). Se cierra con Ctrl+C sin detener Ministack.

## Apagar y empezar de cero

Ministack pierde todo al apagarse, pero Terraform recuerda lo que creó en su archivo de estado. Por eso, al apagar, hay que borrar también ese archivo. Desde la carpeta del repositorio:

```
docker compose down
del terraform\terraform.tfstate terraform\terraform.tfstate.backup
```

Se borran solo esos dos archivos: el estado de AWS real vive en `terraform\terraform.tfstate.d\aws\` y no se toca.

Para levantar de nuevo, repite los pasos 2, 3 y 4. Conviene hacerlo así antes de cada demo, para que la analítica parta vacía.

## Perfil Cyber (alta demanda)

```
cd terraform
terraform apply -var perfil=cyber
```

Sube el límite de la API por tienda de 50 a 500 solicitudes por segundo. El techo de la Lambda `pago` no cambia, porque la pasarela no escala con nosotros. Para volver al perfil normal: `terraform apply`.

## Carga concurrente: cómo responde el sistema en un peak

La Lambda `pago` tiene un techo de 5 ejecuciones simultáneas, el límite de la pasarela. En un peak, los pedidos que no alcanzan cupo reciben `Lambda.TooManyRequestsException`. El coordinador no los rechaza: los reintenta hasta 10 veces, con espera exponencial (2 s, 4 s, 8 s… hasta 30 s) y *jitter* aleatorio, para que no vuelvan todos al mismo tiempo. El pedido **espera su turno**.

Para que se note en la demo, se le agrega latencia a la pasarela simulada:

```
cd terraform
terraform apply -var latencia_pasarela_ms=1000
cd ..\demo
python demo.py carga 30
```

`carga` repone el producto `CALCETIN-100` por `PUT /stock` con 30 unidades y lanza 30 pedidos a la vez, de 1 unidad cada uno. Muestra cómo avanzan y, al final, cuántos terminaron CONFIRMADO o RECHAZADO, con qué motivo, el tiempo de proceso y cuántos reintentos por throttling hubo. Con 1.000 ms de latencia, los 30 se confirman en poco más de un minuto, en tandas de 5, con unos 75 reintentos por throttling (medido en Ministack). Con la regla anterior (3 intentos en ~7 s), la mayoría terminaba RECHAZADO: en una prueba, 25 de 30. Con latencia, cada pedido normal tarda unos 4 s en vez de menos de 1 s.

En el panel, el botón **Carga: 30 pedidos a la vez** hace lo mismo y deja ver cómo avanzan los pedidos en la tabla.

Para volver a la latencia normal: `terraform apply` (sin la variable).

## Desplegar en AWS real

El mismo código de Terraform despliega en una cuenta real de AWS. Ministack y AWS **no comparten estado**: cada entorno tiene su propio *workspace* de Terraform y su archivo de variables.

| Entorno | Workspace | Archivo de variables | Dónde queda el estado |
| --- | --- | --- | --- |
| Ministack | `default` | `envs/ministack.tfvars` (son los valores por defecto) | `terraform/terraform.tfstate` |
| AWS real | `aws` | `envs/aws.tfvars` | `terraform/terraform.tfstate.d/aws/terraform.tfstate` |

Terraform se niega a aplicar si el workspace y el entorno no calzan (por ejemplo, `envs/aws.tfvars` en el workspace `default`). Así, un `apply` en un entorno nunca destruye los recursos del otro.

### 1. Credenciales y variables

Configura las credenciales con `aws configure` (o, en AWS Academy, copia las credenciales temporales del laboratorio a `%USERPROFILE%\.aws\credentials`). Revisa que respondan:

```
aws sts get-caller-identity
```

Edita `terraform\envs\aws.tfvars` y cambia los valores marcados con `CAMBIAR`:

- `bucket_inventario` y `bucket_lake`: nombres únicos en todo AWS (agrega un sufijo propio). Los resultados de Athena quedan en `<bucket_lake>-resultados`.
- `remitente`: SES envía un correo de verificación a esa dirección, y hay que confirmarlo antes de que salgan correos. Mientras la cuenta esté en el *sandbox* de SES, solo llegan correos a direcciones verificadas.
- **Cuentas de laboratorio (AWS Academy):** no permiten crear roles IAM. Descomenta `rol_existente_arn` y pon el ARN del rol del laboratorio (por ejemplo `arn:aws:iam::<cuenta>:role/LabRole`). Con esa variable, ninguna Lambda, Step Functions ni API Gateway crea roles: todos usan ese ARN, y tampoco se crea `rol-analista`. Los roles de mínimo privilegio solo se crean cuando `rol_existente_arn` queda en `null`.
- Si la cuenta tiene un límite bajo de concurrencia de Lambda, descomenta `concurrencia_reservada = false`.

### 2. Desplegar

```
cd terraform
terraform workspace new aws
terraform apply -var-file=envs/aws.tfvars
```

La primera vez se usa `workspace new`. Las siguientes veces basta con `terraform workspace select aws`. Para ver en qué workspace estás: `terraform workspace show`.

### 3. Correr la demo contra AWS

Terraform imprime las variables exactas:

```
terraform output -raw comando_demo_aws
```

Muestra algo así; copia esas líneas y pégalas en la ventana de CMD donde vas a correr la demo:

```
set USAR_AWS_REAL=1
set AWS_DEFAULT_REGION=us-east-1
set API_URL=https://abc123.execute-api.us-east-1.amazonaws.com/demo
set API_KEY=clave-tienda-demo-123
set BUCKET_INVENTARIO=inventario-tiendas-tu-sufijo
set BUCKET_LAKE=lake-pedidos-tu-sufijo
set ATHENA_WORKGROUP=analitica-pedidos
set GLUE_DATABASE=analitica_pedidos
set ROL_ANALISTA_ARN=arn:aws:iam::123456789012:role/rol-analista
```

Después, desde la carpeta `demo`, `python demo.py todo` o `python panel.py` funcionan igual que con Ministack. Las diferencias:

- `salud` revisa la identidad de AWS y que la API responda, en vez de la salud de Ministack.
- `correos` y la tarjeta *Correos* del panel avisan que SES envía de verdad: hay que revisar la bandeja del destinatario.
- La consulta analítica asume `rol-analista` si existe `ROL_ANALISTA_ARN`. Con `rol_existente_arn` usa tus credenciales.

### 4. Volver a Ministack

```
terraform workspace select default
```

### 5. Al terminar: destruir todo en AWS

Ver más abajo: [Después de la demo en AWS](#después-de-la-demo-en-aws-terraform-destroy).

## Si algo falla

| Problema | Solución |
| --- | --- |
| `docker compose` no funciona | Abre Docker Desktop y espera a que diga *Engine running* |
| El puerto 4566 está ocupado | Hay otro emulador corriendo (por ejemplo LocalStack). Revisa con `docker ps` y detenlo |
| `terraform apply` falla después de reiniciar Docker | Ministack perdió su estado. Borra `terraform\terraform.tfstate` y `terraform\terraform.tfstate.backup` y vuelve a correr `terraform apply` |
| `Resource precondition failed` en `guardia_entorno` | El workspace no calza con el entorno. Ministack: `terraform workspace select default`. AWS: `terraform workspace select aws` con `-var-file=envs/aws.tfvars` |
| El panel dice *Ministack no responde* | Docker está cerrado o Ministack se detuvo: `docker compose up -d --wait` |
| El puerto 8080 está ocupado | `set PANEL_PORT=8090` y vuelve a correr `python panel.py` |
| `python` no se encuentra | Prueba con `py` en vez de `python` |
| `ModuleNotFoundError: No module named 'boto3'` | `pip install boto3` |
| Un pedido se queda en PENDIENTE | Revisa los logs: `docker logs ministack --tail 50` |

## Después de la demo en AWS: `terraform destroy`

Los recursos de AWS siguen cobrando mientras existan (poco, pero no cero: logs, almacenamiento, el historial de Step Functions). Al terminar la demo, **destrúyelos**:

```
cd terraform
terraform workspace select aws
terraform destroy -var-file=envs/aws.tfvars
```

Escribe `yes` y espera *Destroy complete*. Los buckets se vacían solos (`force_destroy`). Luego vuelve al workspace de Ministack con `terraform workspace select default`.
