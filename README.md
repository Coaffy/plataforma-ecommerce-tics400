# Plataforma E-Commerce · Backend de pedidos para tiendas PYME

Proyecto del curso **TICS400 Arquitectura Cloud** (Universidad Adolfo Ibáñez), Hito 3: infraestructura como código con Terraform, ensayada en local sobre [Ministack](https://ministack.org) (un emulador de AWS) y desplegada con el mismo código en AWS real.

> **¿Quieres levantarlo?** Sigue la [guía de inicio](GUIA_INICIO.md), que va paso a paso desde cero.

## Qué hace

Es el backend que recibe los pedidos de una tienda online, reserva el stock, cobra el pago y avisa al cliente y a la tienda. También mantiene el stock sincronizado con el inventario de la tienda y, fuera del flujo de pedidos, alimenta una capa analítica que se consulta con Athena.

Un componente coordina cada pedido (AWS Step Functions). Si algún paso falla, por ejemplo porque no hay stock o la pasarela de pago rechaza la tarjeta, el coordinador deshace lo que ya se había hecho: libera el stock o anula el pago.

## Arquitectura

```mermaid
flowchart LR
    T[Tienda PYME] -->|POST /pedidos<br>GET /pedidos/id<br>PUT /stock/sku| API[API Gateway<br>API key + límite por tienda]
    T -->|sube inventario.csv| S3[(S3<br>inventario-tiendas)]

    API --> RP[λ recibir-pedido]
    API --> CP[λ consultar-pedido]
    API -->|PUT /stock| Q
    RP -->|PENDIENTE| PED[(DynamoDB<br>pedidos)]
    RP -->|StartExecution| SF

    subgraph SF[Step Functions · coordinador-pedido]
        direction TB
        R1[Reservar stock] --> R2[Autorizar pago] --> R3[Cobrar y confirmar] --> R4[Avisar]
    end

    SF --> ST[λ stock] --> STK[(DynamoDB<br>stock)]
    SF --> PG[λ pago] --> PAS[Pasarela de pago<br>simulada]
    SF --> NT[λ notificacion] --> SES[SES · correo al cliente]
    SF -->|cambia el estado| PED
    CP --> PED

    S3 -->|evento| Q[SQS<br>cola-sync-stock + DLQ]
    Q --> SY[λ sync-stock] --> STK

    subgraph AN[Capa analítica · fuera del flujo de pedidos]
        direction LR
        EX[λ exportar-eventos] --> LAKE[(S3 lake<br>pedidos/fecha=...)]
        LAKE --> GL[Glue Data Catalog] --> ATH[Athena<br>workgroup analitica-pedidos]
    end

    PED -->|DynamoDB Stream<br>solo CONFIRMADO o RECHAZADO| EX
    ANA[rol-analista] -->|solo lectura| ATH
```

### El recorrido de un pedido

1. La tienda envía `POST /pedidos`. API Gateway valida su API key y aplica su límite de solicitudes.
2. `recibir-pedido` valida el pedido (la `claveIdempotencia` solo admite letras, números, `_` y `-`, hasta 40), lo guarda como **PENDIENTE** en la tabla `pedidos`, inicia el coordinador y responde **202** al instante. Si la tienda reenvía un pedido que sigue PENDIENTE, vuelve a iniciar el coordinador: es idempotente por nombre, así que un primer intento fallido no deja el pedido trabado.
3. El coordinador **reserva el stock** con una escritura condicional: si dos clientes compran la última unidad, solo uno la obtiene.
4. **Autoriza el pago** con la pasarela: el dinero queda retenido, todavía no cobrado.
5. **Cobra**, pasa las unidades de reservadas a vendidas y marca el pedido **CONFIRMADO**.
6. **Avisa** por correo al cliente y envía un webhook firmado a la tienda.
7. La tienda consulta `GET /pedidos/{id}` cuando quiera; la respuesta sale de la tabla, no del coordinador.

Si un paso falla, el pedido termina **RECHAZADO** y se compensa: sin stock no se toca el pago; si el pago falla se libera el stock; si el cobro falla se anula la autorización y se libera el stock. Cada paso tiene 3 reintentos con espera creciente antes de compensar.

Si lo que falla es la propia compensación (no se pudo anular la autorización ni liberar el stock), o el cobro ya se hizo y no se pudo descontar el stock, el pedido queda en **REQUIERE_REVISION**. Ese estado se escribe en la tabla con su motivo y el paso que falló, y la ejecución termina como fallida para que se revise a mano. **Ningún pedido queda en un estado intermedio:** todo camino termina en CONFIRMADO, RECHAZADO o REQUIERE_REVISION.

Hay dos errores que **no** rechazan la venta, porque son transitorios:

- **`StockOcupado`:** dos pedidos tocan el mismo producto al mismo tiempo (`TransactionConflict`) o DynamoDB limita las escrituras. `stock` lo distingue de la falta real de stock (`ConditionalCheckFailed`), y el coordinador reintenta hasta 6 veces con *backoff* y *jitter*.
- **Throttling de Lambda (`Lambda.TooManyRequestsException`):** en un peak, el techo de concurrencia de `pago` deja esperando a los pedidos que no alcanzan cupo. Cada tarea Lambda lo reintenta hasta 10 veces, con espera de 2 s a 30 s y *jitter* completo. El pedido espera su turno en vez de rechazarse.

### Sincronización de stock con la tienda

La tienda es dueña de su inventario físico y lo informa de dos maneras:

- **Archivo:** sube un CSV a S3. S3 genera un evento en `cola-sync-stock` y `sync-stock` actualiza la tabla.
- **API:** `PUT /stock/{sku}` deja el mensaje directo en la misma cola, sin pasar por una Lambda.

Cada actualización trae una **versión**; si llega una más vieja que la guardada, se descarta. El stock disponible se calcula como *stock físico − unidades reservadas*, para no perder las reservas en curso. Si el físico informado es menor que lo ya reservado, el disponible queda en 0 (nunca negativo) y se registra una advertencia.

Cada fila se valida, y una fila inválida se descarta con una advertencia. Si un mensaje no se puede procesar, `sync-stock` informa solo ese mensaje (`ReportBatchItemFailures`): el resto del lote se confirma, y solo el mensaje malo vuelve a la cola y, si sigue fallando, a la DLQ.

### Seguridad

- **Aislamiento entre tiendas.** Cada tienda tiene su propia API key (variable `tiendas` → una `aws_api_gateway_api_key` por tienda). La tienda de cada solicitud sale de la key, nunca del body: `POST /pedidos` responde **403** si el body trae otra tienda, `GET /pedidos/{id}` responde 404 si el pedido es de otra tienda, y en `PUT /stock/{sku}` el sku sale del path y la tienda de la key (API Gateway los pone como atributos del mensaje). Un archivo de inventario solo actualiza las filas de la tienda dueña de su carpeta (`<tienda>/archivo.csv`).
- **IAM sin comodines críticos.** Cada función tiene su rol, su log group (`/aws/lambda/<nombre>`, 14 días de retención) y permisos de logs solo sobre ese grupo. SES solo puede enviar desde la identidad del remitente. API Gateway solo puede invocar cada Lambda por su ruta exacta. El único `Resource = "*"` es `dynamodb:ListStreams`, que AWS no permite acotar por recurso (está justificado en `iam.tf`).
- **Datos sensibles en Step Functions.** Step Functions guarda la entrada de cada ejecución en su historial. Por eso el email del cliente **no** viaja en la entrada: `notificacion` lo lee de la tabla `pedidos` con `GetItem`. El `tokenPago` sí viaja: es un **token de un solo uso emitido por la pasarela** (no el número de tarjeta), así que el historial de Step Functions lo contiene, pero no sirve para un segundo cobro. Nunca se guarda en la tabla ni se escribe en los logs.

### Decisiones de diseño

| Decisión | Por qué |
| --- | --- |
| Step Functions como coordinador | Un solo componente decide el siguiente paso. Cada ejecución queda registrada y los reintentos se definen una sola vez |
| Una sola cola (sync de stock) | El pedido no necesita colas porque lo coordina Step Functions. La cola solo absorbe las ráfagas de cambios de stock |
| Dos tablas: `pedidos` y `stock` | Una responsabilidad cada una. Solo el coordinador cambia el estado de un pedido |
| Idempotencia por `idPedido` | El nombre de la ejecución es el `idPedido`: si la tienda reenvía el pedido, no se procesa dos veces |
| Concurrencia reservada en `pago` | Es un techo, no instancias encendidas: no cuesta y evita superar el límite de la pasarela |
| Un rol IAM por componente | Cada rol tiene permisos solo sobre los recursos que usa |
| Perfil `normal` / `cyber` | Una variable de Terraform sube los límites de la API para un evento de alta demanda |
| Analítica fuera del flujo crítico | Un DynamoDB Stream filtrado alimenta `exportar-eventos`, que escribe solo los pedidos terminados (sin datos personales) en un lake de S3; Glue y Athena consultan ese lake. La analítica nunca lee la tabla operativa: si el lake o Athena fallan, los pedidos siguen funcionando, y el analista (`rol-analista`) no tiene acceso a la operación |
| Reintento con backoff hacia la pasarela | El techo de `pago` protege a la pasarela, pero en un peak deja pedidos esperando. El throttling se reintenta hasta 10 veces con espera exponencial (2 s a 30 s) y *jitter* completo, para que el pedido espere su turno en vez de rechazarse y los reintentos no lleguen todos juntos. `StockOcupado` (conflicto transitorio en DynamoDB) también se reintenta, y solo la falta real de stock rechaza |
| La tienda sale de la API key | El body no decide a nombre de qué tienda se actúa. Cada tienda tiene su key, y una key no puede crear, leer ni cambiar el stock de otra tienda |
| Terraform en módulos y con estado por entorno | `lambda_function`, `datos`, `api`, `coordinador` y `analitica` se componen en `main.tf`. Ministack y AWS real tienen workspaces separados, así que un `apply` en uno no toca el otro |

## Costos

<!-- costos:inicio -->
En AWS real, un pedido cuesta unos **US$ 0,00045**. Un mes normal de 100.000 pedidos sale **≈ US$ 48,42**, un Cyber de 3 días con 600.000 pedidos **≈ US$ 272,80** y un mes con Cyber **≈ US$ 321,21**, con SES en el plan Essentials que reciben las cuentas nuevas (con SES à la carte: US$ 42,42 y US$ 279,21). La demo en AWS cuesta prácticamente cero si se hace `terraform destroy` al terminar. El detalle por servicio y los supuestos están en [COSTOS.md](COSTOS.md); las cifras salen de `scripts/costos.py`.
<!-- costos:fin -->

## Estructura del repositorio

```
.
├── GUIA_INICIO.md            Paso a paso para levantar y usar la demo (Ministack y AWS real)
├── COSTOS.md                 Costos estimados en AWS (salen de scripts/costos.py)
├── docker-compose.yml        Ministack 1.6.1-full (emulador de AWS, con DuckDB para Athena)
│
├── terraform/                Infraestructura como código
│   ├── main.tf               Compone los módulos: datos, Lambdas, coordinador, API y analítica
│   ├── providers.tf          Provider de AWS apuntando a Ministack o a AWS real
│   ├── variables.tf          use_ministack, perfil, tiendas, buckets, rol_existente_arn, etc.
│   ├── locals.tf             Perfiles normal/cyber, mapa de tiendas y guardia de workspace
│   ├── outputs.tf            URL de la API, API key, buckets, Athena, comando_demo_aws
│   ├── .terraform.lock.hcl   Versiones exactas de los providers
│   ├── envs/
│   │   ├── ministack.tfvars  Entorno local (workspace default)
│   │   └── aws.tfvars        Entorno AWS real (workspace aws)
│   └── modules/
│       ├── lambda_function/  Una Lambda: zip, log group (14 días), rol mínimo, función y concurrencia
│       ├── datos/            DynamoDB (pedidos con Stream, stock), S3 inventario, SQS + DLQ, SSM, SES
│       ├── api/              API Gateway: rutas, API key por tienda, plan de uso, integración con SQS
│       ├── coordinador/      Step Functions y su rol
│       └── analitica/        Lake en S3, exportar-eventos, Glue, Athena y rol-analista
│
├── lambdas/                  Código Python de cada función (app.py)
│   ├── recibir_pedido/       Valida, obtiene la tienda desde la API key, guarda PENDIENTE e inicia el coordinador
│   ├── consultar_pedido/     Responde GET /pedidos/{id} (solo pedidos de la propia tienda)
│   ├── stock/                Reservar, vender y liberar (transacción condicional; SinStock vs StockOcupado)
│   ├── pago/                 Autorizar, cobrar y anular (pasarela simulada, con latencia configurable)
│   ├── notificacion/         Correo con SES y webhook firmado a la tienda
│   ├── sync_stock/           Consume la cola y actualiza el stock (fallos parciales por mensaje)
│   └── exportar_eventos/     Stream de pedidos → data lake (solo estados finales, sin datos personales)
│
├── statemachine/
│   └── coordinador.asl.json.tpl   Definición del coordinador (Amazon States Language)
│
└── demo/
    ├── panel.py + panel.html Panel web de la demo (http://localhost:8080)
    ├── demo.py               La misma demo, desde la terminal
    ├── analitica.py          Consultas en Athena (las usan demo.py y el panel)
    └── datos/inventario.csv  Inventario de ejemplo
```

## Cómo se cumple el Hito 3

| Requisito | Dónde se ve |
| --- | --- |
| Infraestructura declarativa en Terraform | Carpeta `terraform/` |
| 1. `terraform apply` contra Ministack | [Guía de inicio, paso 3](GUIA_INICIO.md#paso-3-desplegar-la-infraestructura-con-terraform) |
| 2. Ejecución en la nube | Se despliega en **AWS real** con el mismo código: workspace `aws` y `envs/aws.tfvars`, con estado separado del de Ministack. `terraform output -raw comando_demo_aws` entrega las variables para correr la demo contra AWS ([guía](GUIA_INICIO.md#desplegar-en-aws-real)). Ministack es el entorno local de ensayo; no es la nube |
| 3. Transacción completa: archivo al storage, evento en la cola, cómputo y base de datos | Botón **Subir inventario a S3** del panel, o `python demo.py inventario`: S3 → `cola-sync-stock` → `sync-stock` → DynamoDB |
| 3. Flujo de un pedido de punta a punta | Botones de pedido del panel, o `python demo.py pedido ok`. Con compensación: `pedido caida` y `pedido rechazado` |
| 3. Comportamiento ante un peak | Botón **Carga: 30 pedidos a la vez**, o `python demo.py carga 30` (con `latencia_pasarela_ms`) |
| 4. Consulta analítica final | Capa analítica como infraestructura (`terraform/modules/analitica`): DynamoDB Stream → `exportar-eventos` → S3 lake → Glue → Athena, consultada como `rol-analista`. Botón **Consultar en Athena** del panel, o `python demo.py analitica` |
| Seguridad e IAM sin comodines críticos | Un rol y un log group por función, SES acotado a su identidad, aislamiento entre tiendas (`python demo.py aislamiento`). Ver [Seguridad](#seguridad) |

## Diferencias entre la demo local y AWS real

- **`GET /pedidos/{id}`:** en AWS puede resolverse con una integración directa de API Gateway con DynamoDB. Ministack no emula esa integración, así que en la demo lo atiende una Lambda mínima (`consultar-pedido`).
- **Pasarela de pago:** es simulada. El token `tok_aprobada` aprueba, `tok_rechazada` rechaza y `tok_caida` simula que no responde.
- **Correos y webhook:** Ministack guarda los correos en vez de enviarlos, y el webhook a la tienda solo se registra en el log mientras `webhook_url` esté vacío.
- **Athena:** Ministack lo emula con DuckDB, por eso `docker-compose.yml` usa la imagen `-full` con versión fija. DuckDB no tiene algunas funciones de Athena/Trino (por ejemplo `from_iso8601_timestamp`). Por eso `exportar-eventos` calcula el tiempo de proceso en milisegundos al exportar, y las consultas usan solo SQL que funciona en ambos motores.
- **Throttling de Lambda:** Ministack sí aplica la concurrencia reservada, pero Step Functions informa el rechazo como `Lambda.Unknown` (con `TooManyRequestsException` en la causa), en vez de `Lambda.TooManyRequestsException`. Por eso, solo cuando `use_ministack = true`, Terraform agrega `Lambda.Unknown` al mismo `Retry` de throttling (en `terraform/modules/coordinador/main.tf`). La definición que se despliega en AWS no lo incluye. Ministack acepta `MaxDelaySeconds` y `JitterStrategy`.
- **Tienda desde la API key:** en AWS, API Gateway entrega el `apiKeyId` validado a la Lambda (`requestContext.identity.apiKeyId`) y al template de SQS (`$context.identity.apiKeyId`), y las funciones lo traducen a la tienda. Ministack valida la API key (sin key o con una key falsa responde 403), pero no entrega `apiKeyId`, y su VTL no tiene `#if`. Plan B, solo con `use_ministack = true`: las funciones usan el header `x-api-key` (que API Gateway ya validó) y lo comparan por su sha256 con el mapa de tiendas, y `PUT /stock` agrega la key validada como atributo del mensaje. En AWS ese atributo no existe y el mapa por sha256 queda vacío.
- **Concurrencia aprovisionada:** para el perfil `cyber` está escrita y comentada en `terraform/main.tf`, porque Ministack no la emula.
- **Estado de Terraform:** cada entorno tiene el suyo (workspace `default` para Ministack y `aws` para AWS real), y una guardia impide aplicar con la combinación cruzada.
