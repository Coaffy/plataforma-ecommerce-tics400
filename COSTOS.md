# Costos estimados en AWS

Cuánto costaría operar la plataforma en AWS real. La demo local con Ministack no tiene costo.

**Supuestos:** precios de lista de AWS en `us-east-1`, sin capa gratuita. Lambda en x86 con 256 MB. Unos 10 pasos del coordinador por pedido. Los volúmenes son supuestos de diseño, no datos medidos.

## Resumen

| Escenario | Volumen | Costo aproximado |
| --- | --- | --- |
| Costo por pedido | 1 pedido | **US$ 0,00044** (≈ US$ 0,44 por cada 1.000 pedidos) |
| Mes normal | 100.000 pedidos + 300.000 cambios de stock | **≈ US$ 47 al mes** |
| Cyber de 3 días | 600.000 pedidos | **≈ US$ 270** |
| 2 instancias encendidas de `recibir-pedido`, solo durante el Cyber | 2 × 72 horas | **≈ US$ 0,54** |
| Comparación: 10 instancias encendidas todo el mes | 10 × 720 horas | ≈ US$ 27 al mes |

En un día normal el costo fijo es prácticamente cero: todo se cobra por uso. La concurrencia reservada (el techo de `pago` y `sync-stock`) no tiene costo; solo la concurrencia aprovisionada se cobra por hora, y por eso se usa únicamente en la ventana del Cyber.

## Costo por pedido, servicio por servicio

| Servicio | Uso por pedido | Precio de lista | Costo por pedido |
| --- | --- | --- | --- |
| Step Functions (Standard) | ~10 transiciones de estado | US$ 0,025 por 1.000 transiciones | US$ 0,000250 |
| SES | 1 correo al cliente | US$ 0,16 por 1.000 correos | US$ 0,000160 |
| Lambda (cómputo) | 6 invocaciones, ~0,98 GB-s en total | US$ 0,0000166667 por GB-s | US$ 0,000016 |
| Lambda (solicitudes) | 6 invocaciones | US$ 0,20 por millón | US$ 0,000001 |
| API Gateway REST | 1 POST + 2 GET | US$ 3,50 por millón | US$ 0,000011 |
| DynamoDB (bajo demanda) | ~7 escrituras + lecturas | US$ 0,625 por millón de escrituras | US$ 0,000004 |
| **Total** | | | **≈ US$ 0,00044** |

**Step Functions es el 57 % del costo** y SES el 36 %. Lo de Step Functions es el precio de ejecutar cada paso una sola vez y guardar el historial de cada pedido. Si hubiera que bajar costos, el primer candidato es Step Functions Express, a cambio de perder esas dos garantías.

## Mes normal (100.000 pedidos), servicio por servicio

| Servicio | Costo al mes |
| --- | --- |
| Step Functions | US$ 25,0 |
| SES | US$ 16,0 |
| Lambda | US$ 1,8 |
| Sincronización de stock (API Gateway, SQS, Lambda y DynamoDB para 300.000 cambios) | US$ 1,7 |
| API Gateway (pedidos) | US$ 1,1 |
| CloudWatch Logs | ~US$ 1,0 |
| DynamoDB (pedidos y stock, más almacenamiento) | US$ 0,5 |
| **Total** | **≈ US$ 47** |

## Cyber (3 días, 600.000 pedidos)

| Concepto | Costo |
| --- | --- |
| 600.000 pedidos × US$ 0,00044 | ≈ US$ 265 |
| 2 instancias aprovisionadas de `recibir-pedido` × 72 horas (256 MB, US$ 0,0000041667 por GB-s) | ≈ US$ 0,54 |
| Sincronización de stock y logs | unos pocos dólares |
| **Total** | **≈ US$ 270** |

Los precios pueden cambiar. Para un cálculo actualizado, usa la [calculadora de AWS](https://calculator.aws/).
