# Costos estimados en AWS

Cuánto costaría operar la plataforma en AWS real. La demo local con Ministack no tiene costo.

> Este archivo lo genera `python scripts/costos.py --escribir`. Los precios y volúmenes son constantes de ese script; para cambiar un supuesto, edítalo ahí y vuelve a generar.

**Supuestos:** precios de lista de AWS en `us-east-1`, sin capa gratuita, revisados en diciembre de 2026. Lambda en x86 con 256 MB. Unas 10 transiciones del coordinador por pedido. Un mes normal tiene 100.000 pedidos y 300.000 cambios de stock; un Cyber de 3 días, 600.000 pedidos. El almacenamiento acumulado se calcula con 12 meses de historia. Los volúmenes son supuestos de diseño, no datos medidos.

## Resumen

| Escenario | Volumen | SES Essentials (por defecto) | SES à la carte |
| --- | --- | --- | --- |
| Costo por pedido | 1 pedido | **US$ 0,00045** | US$ 0,00039 |
| Mes normal | 100.000 pedidos + 300.000 cambios de stock | **≈ US$ 48,42** | ≈ US$ 42,42 |
| Cyber de 3 días (solo esos días) | 600.000 pedidos | **≈ US$ 272,80** | ≈ US$ 236,80 |
| **Mes con Cyber** (mes normal + 3 días de Cyber) | 700.000 pedidos | **≈ US$ 321,21** | ≈ US$ 279,21 |
| 2 instancias encendidas de `recibir-pedido`, solo durante el Cyber | 2 × 72 horas | ≈ US$ 0,54 | ≈ US$ 0,54 |
| Demo del Hito 3 en AWS, con `terraform destroy` al terminar | ~150 pedidos y 40 consultas | ≈ US$ 0,07 (prácticamente cero) | ≈ igual |

En un día normal el costo fijo es prácticamente cero: todo se cobra por uso. La concurrencia reservada (el techo de `pago` y `sync-stock`) no tiene costo; solo la concurrencia aprovisionada se cobra por hora, y por eso se usa únicamente en la ventana del Cyber.

**Demo en AWS:** la demo del Hito 3 dura unas horas y procesa unos pocos pedidos. No hay nada que se cobre por hora (ni concurrencia aprovisionada ni servidores), así que cuesta centavos. Lo importante es correr `terraform destroy` al terminar, para que no queden logs, objetos ni historial guardados indefinidamente (ver la [guía](GUIA_INICIO.md#después-de-la-demo-en-aws-terraform-destroy)).

## SES: plan Essentials o à la carte

Desde el 21 de julio de 2026, las cuentas nuevas de AWS (y las regiones sin uso de SES desde junio de 2025) parten en el **plan Essentials** de SES: **US$ 0,16 por 1.000 correos**, que incluye las herramientas de entregabilidad. La modalidad **à la carte** sigue disponible a **US$ 0,10 por 1.000**, y se puede cambiar en cualquier momento. Para este proyecto, que envía un correo por pedido y no usa las herramientas de entregabilidad, à la carte es más barato:

| Escenario | Essentials (US$ 0,16 / 1.000) | À la carte (US$ 0,10 / 1.000) | Diferencia |
| --- | --- | --- | --- |
| Mes normal | US$ 48,42 | US$ 42,42 | US$ 6,00 |
| Mes con Cyber | US$ 321,21 | US$ 279,21 | US$ 42,00 |

Las cifras de este documento usan Essentials, porque es lo que recibe una cuenta nueva sin cambiar nada.

## Costo por pedido, servicio por servicio

| Servicio | Uso por pedido | Precio de lista | Costo por pedido |
| --- | --- | --- | --- |
| Step Functions (Standard) | ~10 transiciones de estado | US$ 0,025 por 1.000 transiciones | US$ 0,000250 |
| SES | 1 correo al cliente | US$ 0,16 por 1.000 (Essentials) | US$ 0,000160 |
| Lambda (cómputo) | 9 invocaciones, ~0,77 GB-s en total | US$ 0,0000166667 por GB-s | US$ 0,000013 |
| Lambda (solicitudes) | 9 invocaciones | US$ 0,20 por millón | US$ 0,000002 |
| API Gateway REST | 1 POST + 2 GET | US$ 3,50 por millón | US$ 0,000010 |
| DynamoDB (bajo demanda) | ~16 WRU + 1,5 RRU | US$ 0,625 por millón de WRU; US$ 0,125 por millón de RRU | US$ 0,000010 |
| S3 (lake) | 1 PUT de exportar-eventos | US$ 0,005 por 1.000 PUT | US$ 0,000005 |
| CloudWatch Logs (ingesta) | ~5 KB | US$ 0,50 por GB | US$ 0,000002 |
| **Total** |  |  | **≈ US$ 0,00045** |

**Lambda: 9 invocaciones por pedido.** `recibir-pedido`, 2 de `stock` (reservar y vender), 2 de `pago` (autorizar y cobrar), `notificacion`, los 2 `GET /pedidos/{id}` que atiende `consultar-pedido` y 1 de `exportar-eventos`. El detalle de duración de cada una está en `scripts/costos.py`.

**Step Functions es el 55 % del costo** y SES el 35 %. Lo de Step Functions es el precio de ejecutar cada paso una sola vez y guardar el historial de cada pedido. Si hubiera que bajar costos, el primer candidato es Step Functions Express, a cambio de perder esas dos garantías.

## Mes normal (100.000 pedidos), servicio por servicio

| Servicio | Costo al mes |
| --- | --- |
| Step Functions | US$ 25,00 |
| SES (Essentials) | US$ 16,00 |
| Lambda (incluye exportar-eventos) | US$ 1,46 |
| Sincronización de stock (API Gateway, SQS, Lambda, DynamoDB y logs para 300.000 cambios) | US$ 2,05 |
| API Gateway (pedidos) | US$ 1,05 |
| CloudWatch Logs: ingesta de los pedidos | US$ 0,24 |
| CloudWatch Logs: almacenamiento, con retención de 14 días | US$ 0,01 |
| DynamoDB (pedidos y stock, más 12 meses de almacenamiento) | US$ 1,59 |
| S3 lake: escrituras | US$ 0,50 |
| S3 lake: almacenamiento (12 meses de pedidos) | US$ 0,01 |
| Athena (2.400 consultas al mes) | US$ 0,50 |
| Glue Data Catalog | US$ 0,01 |
| **Total** | **≈ US$ 48,42** |

## Capa analítica

La analítica está fuera del flujo de pedidos y cuesta poco:

- **`exportar-eventos` se invoca solo para los estados finales.** El filtro del event source mapping deja pasar únicamente CONFIRMADO y RECHAZADO, así que hay 1 invocación por pedido y no 4 o 5 (una por cada cambio de estado). Los registros filtrados no se cobran, y leer el Stream desde Lambda tampoco.
- **S3:** 1 PUT por pedido (US$ 0,50 al mes) y unos 0,45 KB por pedido. Un año de pedidos ocupa ~0,51 GB (US$ 0,01 al mes). Los resultados de Athena se borran a los 7 días.
- **Athena:** US$ 5 por TB escaneado, con un mínimo de 10 MB por consulta. Con 2.400 consultas al mes que leen un mes de datos (~44 MB cada una): US$ 0,50 al mes. El workgroup tiene un tope de 1 GB por consulta. Si el volumen creciera, convertir el lake a Parquet bajaría el escaneo en un 80 % a 90 %.
- **Glue Data Catalog:** 2 objetos (base y tabla; las particiones se proyectan y no se guardan) y ~3 solicitudes por consulta: US$ 0,01 al mes. De hecho, queda dentro del primer millón de objetos y de solicitudes, que es gratis.

## Logs: la retención de 14 días acota el almacenamiento

Cada función tiene su log group con `retention_in_days = 14`. Sin retención, los logs se guardan para siempre y su costo crece cada mes:

| Almacenamiento de logs | GB guardados | Costo al mes |
| --- | --- | --- |
| Con retención de 14 días (estable) | 0,36 | US$ 0,01 |
| Sin retención, después de 12 meses (y sigue creciendo) | 9,16 | US$ 0,27 |

La ingesta (US$ 0,50 por GB) se paga igual en los dos casos; la retención solo acota lo que queda guardado.

## Cyber (3 días, 600.000 pedidos)

| Concepto | Costo |
| --- | --- |
| 600.000 pedidos × US$ 0,00045 | US$ 271,57 |
| 2 instancias aprovisionadas de `recibir-pedido` × 72 horas (256 MB, US$ 0,0000041667 por GB-s) | US$ 0,54 |
| Sincronización de stock (100.000 cambios) | US$ 0,68 |
| **Total de los 3 días** | **≈ US$ 272,80** |

| Escenario | Costo |
| --- | --- |
| Mes normal | US$ 48,42 |
| 3 días de Cyber | US$ 272,80 |
| **Mes con Cyber** | **≈ US$ 321,21** |

### Sobrecosto de los reintentos en un Cyber

En Step Functions Standard **cada reintento cuenta como una transición de estado**. Si en el Cyber la pasarela se satura y el techo de `pago` hace que el 20 % de los pedidos necesite 3 reintentos extra, son 360.000 transiciones adicionales: **US$ 9,00** más en los 3 días (3,3 % del Cyber). Las invocaciones de Lambda que se rechazan por throttling no se cobran. Es un costo bajo comparado con la alternativa, que sería rechazar esas ventas.

Los precios pueden cambiar. Para un cálculo actualizado, usa la [calculadora de AWS](https://calculator.aws/).
