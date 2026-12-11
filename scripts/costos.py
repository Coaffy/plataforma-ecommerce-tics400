"""Estimacion de costos de la plataforma en AWS real (us-east-1).

Todos los precios y volumenes son constantes de este archivo. COSTOS.md y el
resumen de costos del README salen de aqui:

    python scripts/costos.py              imprime las tablas
    python scripts/costos.py --escribir   reescribe COSTOS.md y el resumen del README

Precios de lista de us-east-1, sin capa gratuita, revisados en diciembre de 2026.
"""
import os
import re
import sys

# ---------------------------------------------------------------- precios (US$)

P = {
    "sfn_transicion": 0.025 / 1_000,            # Step Functions Standard, por transicion de estado
    "lambda_solicitud": 0.20 / 1_000_000,       # Lambda, por invocacion
    "lambda_gb_s": 0.0000166667,                # Lambda x86, por GB-segundo
    "lambda_aprov_gb_s": 0.0000041667,          # Lambda, concurrencia aprovisionada, por GB-s encendido
    "apigw_solicitud": 3.50 / 1_000_000,        # API Gateway REST, primeros 333 millones
    "ddb_escritura": 0.625 / 1_000_000,         # DynamoDB bajo demanda, por WRU
    "ddb_lectura": 0.125 / 1_000_000,           # DynamoDB bajo demanda, por RRU
    "ddb_gb_mes": 0.25,                         # DynamoDB, almacenamiento por GB-mes
    "ses_essentials": 0.16 / 1_000,             # SES, plan Essentials (defecto de cuentas nuevas desde jul-2026)
    "ses_a_la_carte": 0.10 / 1_000,             # SES, modalidad a la carte
    "sqs_solicitud": 0.40 / 1_000_000,          # SQS estandar
    "s3_put": 0.005 / 1_000,                    # S3 Standard, PUT
    "s3_gb_mes": 0.023,                         # S3 Standard, almacenamiento por GB-mes
    "athena_tb": 5.00,                          # Athena, por TB escaneado (minimo 10 MB por consulta)
    "glue_solicitud": 1.00 / 1_000_000,         # Glue Data Catalog, por solicitud
    "glue_objeto_mes": 1.00 / 100_000,          # Glue Data Catalog, por objeto guardado al mes
    "logs_gb_ingesta": 0.50,                    # CloudWatch Logs, ingesta por GB
    "logs_gb_mes": 0.03,                        # CloudWatch Logs, almacenamiento por GB-mes
}
SES_PLAN = "ses_essentials"
GB = 1024 ** 3
TB = 1024 ** 4
MB = 1024 ** 2
KB = 1024

# ---------------------------------------------------------------- volumenes (supuestos de diseno)

PEDIDOS_MES = 100_000
CAMBIOS_STOCK_MES = 300_000
PEDIDOS_CYBER = 600_000            # en 3 dias
CAMBIOS_STOCK_CYBER = 100_000
HORAS_CYBER = 72
INSTANCIAS_APROVISIONADAS = 2      # solo recibir-pedido, solo durante el Cyber
MEMORIA_GB = 0.25                  # 256 MB en todas las funciones

TRANSICIONES_POR_PEDIDO = 10       # camino feliz: 9 estados + inicio
# Invocaciones de Lambda por pedido: (funcion, invocaciones, ms facturados por invocacion)
INVOCACIONES = [
    ("recibir-pedido", 1, 400),
    ("consultar-pedido (2 GET)", 2, 80),
    ("stock (reservar y vender)", 2, 150),
    ("pago (autorizar y cobrar)", 2, 700),
    ("notificacion", 1, 600),
    ("exportar-eventos (solo estado final)", 1, 200),
]
API_POR_PEDIDO = 3                 # 1 POST + 2 GET
WRU_POR_PEDIDO = 16                # PutItem 2 + 3 cambios de estado x 2 + 2 transacciones x 2 items x 2
RRU_POR_PEDIDO = 1.5               # GetItem del email (0,5) + 2 GET (0,5 c/u), lectura eventual
CORREOS_POR_PEDIDO = 1
PUT_LAKE_POR_PEDIDO = 1
KB_LAKE_POR_PEDIDO = 0.45          # una linea JSON por pedido
KB_LOGS_POR_PEDIDO = 5             # START/END/REPORT de 9 invocaciones + mensajes propios
KB_PEDIDO_DYNAMODB = 2

# Sincronizacion de stock, por cambio: PUT /stock, 3 solicitudes SQS (enviar, recibir, borrar),
# 1 invocacion de sync-stock de 200 ms, 1 WRU, 1 KB de logs.
STOCK_API, STOCK_SQS, STOCK_MS, STOCK_WRU, STOCK_KB_LOGS = 1, 3, 200, 1, 1

# Capa analitica.
CONSULTAS_ATHENA_MES = 2_400       # 4 consultas x 20 veces al dia x 30 dias
SOLICITUDES_GLUE_POR_CONSULTA = 3
OBJETOS_GLUE = 2                   # base + tabla (las particiones se proyectan: no se guardan)
MESES_HISTORIA = 12                # almacenamiento acumulado de un ano (lake, DynamoDB y logs sin retencion)
RETENCION_LOGS_DIAS = 14

# Reintentos en un Cyber con throttling en pago.
PORC_PEDIDOS_CON_REINTENTOS = 0.20
REINTENTOS_EXTRA = 3

# Demo en AWS (unas horas, luego terraform destroy).
PEDIDOS_DEMO = 150
CONSULTAS_ATHENA_DEMO = 40


# ---------------------------------------------------------------- calculo

def n(x):
    """Entero con punto de miles (formato chileno)."""
    return f"{x:,.0f}".replace(",", ".")


def usd(x, dec=2):
    s = f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"US$ {s}"


def por_pedido(ses=SES_PLAN):
    inv = sum(n for _, n, _ in INVOCACIONES)
    gb_s = sum(n * ms / 1000 * MEMORIA_GB for _, n, ms in INVOCACIONES)
    return [
        ("Step Functions (Standard)", f"~{TRANSICIONES_POR_PEDIDO} transiciones de estado", "US$ 0,025 por 1.000 transiciones",
         TRANSICIONES_POR_PEDIDO * P["sfn_transicion"]),
        ("SES", f"{CORREOS_POR_PEDIDO} correo al cliente",
         "US$ 0,16 por 1.000 (Essentials)" if ses == "ses_essentials" else "US$ 0,10 por 1.000 (à la carte)",
         CORREOS_POR_PEDIDO * P[ses]),
        ("Lambda (cómputo)", f"{inv} invocaciones, ~{gb_s:.2f} GB-s en total".replace(".", ","), "US$ 0,0000166667 por GB-s",
         gb_s * P["lambda_gb_s"]),
        ("Lambda (solicitudes)", f"{inv} invocaciones", "US$ 0,20 por millón", inv * P["lambda_solicitud"]),
        ("API Gateway REST", "1 POST + 2 GET", "US$ 3,50 por millón", API_POR_PEDIDO * P["apigw_solicitud"]),
        ("DynamoDB (bajo demanda)", f"~{WRU_POR_PEDIDO} WRU + {RRU_POR_PEDIDO:g} RRU".replace(".", ","),
         "US$ 0,625 por millón de WRU; US$ 0,125 por millón de RRU",
         WRU_POR_PEDIDO * P["ddb_escritura"] + RRU_POR_PEDIDO * P["ddb_lectura"]),
        ("S3 (lake)", "1 PUT de exportar-eventos", "US$ 0,005 por 1.000 PUT", PUT_LAKE_POR_PEDIDO * P["s3_put"]),
        ("CloudWatch Logs (ingesta)", f"~{KB_LOGS_POR_PEDIDO} KB", "US$ 0,50 por GB",
         KB_LOGS_POR_PEDIDO * KB / GB * P["logs_gb_ingesta"]),
    ]


def costo_pedido(ses=SES_PLAN):
    return sum(c for *_, c in por_pedido(ses))


def costo_cambio_stock():
    return (STOCK_API * P["apigw_solicitud"] + STOCK_SQS * P["sqs_solicitud"] + P["lambda_solicitud"]
            + STOCK_MS / 1000 * MEMORIA_GB * P["lambda_gb_s"] + STOCK_WRU * P["ddb_escritura"]
            + STOCK_KB_LOGS * KB / GB * P["logs_gb_ingesta"])


def analitica_mes(pedidos_mes=PEDIDOS_MES):
    # Cada consulta escanea un mes de datos (filtrando por la particion fecha), con el minimo de 10 MB.
    bytes_mes = pedidos_mes * KB_LAKE_POR_PEDIDO * KB
    escaneo = max(bytes_mes, 10 * MB)
    athena = CONSULTAS_ATHENA_MES * escaneo / TB * P["athena_tb"]
    glue = (CONSULTAS_ATHENA_MES * SOLICITUDES_GLUE_POR_CONSULTA * P["glue_solicitud"]
            + OBJETOS_GLUE * P["glue_objeto_mes"])
    lake = bytes_mes * MESES_HISTORIA / GB * P["s3_gb_mes"]
    return athena, glue, lake


def logs_almacenamiento(retencion=True):
    gb_mes = (PEDIDOS_MES * KB_LOGS_POR_PEDIDO + CAMBIOS_STOCK_MES * STOCK_KB_LOGS) * KB / GB
    guardado = gb_mes * RETENCION_LOGS_DIAS / 30 if retencion else gb_mes * MESES_HISTORIA
    return guardado * P["logs_gb_mes"], guardado


def mes_normal(ses=SES_PLAN):
    pedidos_sin_logs = [(s, c) for s, *_, c in por_pedido(ses)]
    def servicio(nombre):
        return PEDIDOS_MES * sum(c for s, c in pedidos_sin_logs if s.startswith(nombre))
    athena, glue, lake = analitica_mes()
    logs_guardados, _ = logs_almacenamiento(True)
    ddb_storage = PEDIDOS_MES * KB_PEDIDO_DYNAMODB * KB * MESES_HISTORIA / GB * P["ddb_gb_mes"]
    filas = [
        ("Step Functions", servicio("Step Functions")),
        ("SES" + (" (Essentials)" if ses == "ses_essentials" else " (à la carte)"), servicio("SES")),
        ("Lambda (incluye exportar-eventos)", servicio("Lambda")),
        (f"Sincronización de stock (API Gateway, SQS, Lambda, DynamoDB y logs para {n(CAMBIOS_STOCK_MES)} cambios)",
         CAMBIOS_STOCK_MES * costo_cambio_stock()),
        ("API Gateway (pedidos)", servicio("API Gateway")),
        ("CloudWatch Logs: ingesta de los pedidos", servicio("CloudWatch")),
        (f"CloudWatch Logs: almacenamiento, con retención de {RETENCION_LOGS_DIAS} días", logs_guardados),
        (f"DynamoDB (pedidos y stock, más {MESES_HISTORIA} meses de almacenamiento)", servicio("DynamoDB") + ddb_storage),
        ("S3 lake: escrituras", servicio("S3")),
        (f"S3 lake: almacenamiento ({MESES_HISTORIA} meses de pedidos)", lake),
        (f"Athena ({n(CONSULTAS_ATHENA_MES)} consultas al mes)", athena),
        ("Glue Data Catalog", glue),
    ]
    return filas, sum(c for _, c in filas)


def cyber(ses=SES_PLAN):
    aprov = INSTANCIAS_APROVISIONADAS * HORAS_CYBER * 3600 * MEMORIA_GB * P["lambda_aprov_gb_s"]
    filas = [
        (f"{n(PEDIDOS_CYBER)} pedidos × {usd(costo_pedido(ses), 5)}", PEDIDOS_CYBER * costo_pedido(ses)),
        (f"{INSTANCIAS_APROVISIONADAS} instancias aprovisionadas de `recibir-pedido` × {HORAS_CYBER} horas "
         f"(256 MB, US$ 0,0000041667 por GB-s)", aprov),
        (f"Sincronización de stock ({n(CAMBIOS_STOCK_CYBER)} cambios)", CAMBIOS_STOCK_CYBER * costo_cambio_stock()),
    ]
    return filas, sum(c for _, c in filas)


def sobrecosto_reintentos():
    transiciones = PEDIDOS_CYBER * PORC_PEDIDOS_CON_REINTENTOS * REINTENTOS_EXTRA
    return transiciones, transiciones * P["sfn_transicion"]


def demo_aws():
    athena = CONSULTAS_ATHENA_DEMO * 10 * MB / TB * P["athena_tb"]
    return PEDIDOS_DEMO * costo_pedido() + athena


GRUPOS = ["Step Functions", "SES", "Lambda", "Sincronización de stock", "DynamoDB", "API Gateway"]


def _grupo(nombre):
    return next((g for g in GRUPOS if nombre.startswith(g)), "Resto")


def por_servicio(ses=SES_PLAN):
    """Mes normal y mes con Cyber agrupados por servicio (lo usa el panel de la demo).

    Las filas suman exactamente los totales de mes_normal() y mes_normal() + cyber().
    """
    filas = {g: [0.0, 0.0] for g in GRUPOS + ["Resto"]}
    for nombre, costo in mes_normal(ses)[0]:
        filas[_grupo(nombre)][0] += costo
        filas[_grupo(nombre)][1] += costo
    for nombre, *_, costo in por_pedido(ses):
        filas[_grupo(nombre)][1] += PEDIDOS_CYBER * costo
    cy = dict(zip(["pedidos", "aprovisionada", "stock"], [c for _, c in cyber(ses)[0]]))
    filas["Lambda"][1] += cy["aprovisionada"]
    filas["Sincronización de stock"][1] += cy["stock"]
    return {
        "region": "us-east-1",
        "pedido": costo_pedido(ses),
        "normal": mes_normal(ses)[1],
        "mesCyber": mes_normal(ses)[1] + cyber(ses)[1],
        "demo": demo_aws(),
        "pedidosMes": PEDIDOS_MES,
        "pedidosCyber": PEDIDOS_CYBER,
        "servicios": [{"servicio": g, "normal": v[0], "mesCyber": v[1]} for g, v in filas.items()],
    }


# ---------------------------------------------------------------- salida

def tabla(cabecera, filas):
    out = ["| " + " | ".join(cabecera) + " |", "| " + " | ".join("---" for _ in cabecera) + " |"]
    out += ["| " + " | ".join(str(c) for c in f) + " |" for f in filas]
    return "\n".join(out)


def resumen():
    pp = costo_pedido()
    _, normal = mes_normal()
    _, normal_alc = mes_normal("ses_a_la_carte")
    _, cy = cyber()
    _, cy_alc = cyber("ses_a_la_carte")
    return {
        "pedido": pp, "pedido_alc": costo_pedido("ses_a_la_carte"),
        "normal": normal, "normal_alc": normal_alc, "cyber": cy, "cyber_alc": cy_alc,
        "mes_cyber": normal + cy, "mes_cyber_alc": normal_alc + cy_alc,
    }


def costos_md():
    r = resumen()
    filas_pp = por_pedido()
    total_pp = r["pedido"]
    sfn_pct = filas_pp[0][3] / total_pp * 100
    ses_pct = filas_pp[1][3] / total_pp * 100
    filas_mes, total_mes = mes_normal()
    filas_cy, total_cy = cyber()
    trans, extra = sobrecosto_reintentos()
    logs_con, gb_con = logs_almacenamiento(True)
    logs_sin, gb_sin = logs_almacenamiento(False)
    athena, glue, lake = analitica_mes()
    aprov = filas_cy[1][1]
    inv = sum(n for _, n, _ in INVOCACIONES)
    d = lambda x: usd(x, 2)

    partes = [f"""# Costos estimados en AWS

Cuánto costaría operar la plataforma en AWS real. La demo local con Ministack no tiene costo.

> Este archivo lo genera `python scripts/costos.py --escribir`. Los precios y volúmenes son constantes de ese script; para cambiar un supuesto, edítalo ahí y vuelve a generar.

**Supuestos:** precios de lista de AWS en `us-east-1`, sin capa gratuita, revisados en diciembre de 2026. Lambda en x86 con 256 MB. Unas {TRANSICIONES_POR_PEDIDO} transiciones del coordinador por pedido. Un mes normal tiene {n(PEDIDOS_MES)} pedidos y {n(CAMBIOS_STOCK_MES)} cambios de stock; un Cyber de 3 días, {n(PEDIDOS_CYBER)} pedidos. El almacenamiento acumulado se calcula con {MESES_HISTORIA} meses de historia. Los volúmenes son supuestos de diseño, no datos medidos.

## Resumen

"""]
    partes.append(tabla(["Escenario", "Volumen", "SES Essentials (por defecto)", "SES à la carte"], [
        ("Costo por pedido", "1 pedido", f"**{usd(r['pedido'], 5)}**", usd(r["pedido_alc"], 5)),
        ("Mes normal", f"{n(PEDIDOS_MES)} pedidos + {n(CAMBIOS_STOCK_MES)} cambios de stock",
         f"**≈ {d(r['normal'])}**", f"≈ {d(r['normal_alc'])}"),
        ("Cyber de 3 días (solo esos días)", f"{n(PEDIDOS_CYBER)} pedidos", f"**≈ {d(r['cyber'])}**", f"≈ {d(r['cyber_alc'])}"),
        ("**Mes con Cyber** (mes normal + 3 días de Cyber)", f"{n(PEDIDOS_MES + PEDIDOS_CYBER)} pedidos",
         f"**≈ {d(r['mes_cyber'])}**", f"≈ {d(r['mes_cyber_alc'])}"),
        (f"{INSTANCIAS_APROVISIONADAS} instancias encendidas de `recibir-pedido`, solo durante el Cyber",
         f"{INSTANCIAS_APROVISIONADAS} × {HORAS_CYBER} horas", f"≈ {d(aprov)}", f"≈ {d(aprov)}"),
        ("Demo del Hito 3 en AWS, con `terraform destroy` al terminar", f"~{PEDIDOS_DEMO} pedidos y {CONSULTAS_ATHENA_DEMO} consultas",
         f"≈ {d(demo_aws())} (prácticamente cero)", "≈ igual"),
    ]))
    partes.append(f"""

En un día normal el costo fijo es prácticamente cero: todo se cobra por uso. La concurrencia reservada (el techo de `pago` y `sync-stock`) no tiene costo; solo la concurrencia aprovisionada se cobra por hora, y por eso se usa únicamente en la ventana del Cyber.

**Demo en AWS:** la demo del Hito 3 dura unas horas y procesa unos pocos pedidos. No hay nada que se cobre por hora (ni concurrencia aprovisionada ni servidores), así que cuesta centavos. Lo importante es correr `terraform destroy` al terminar, para que no queden logs, objetos ni historial guardados indefinidamente (ver la [guía](GUIA_INICIO.md#después-de-la-demo-en-aws-terraform-destroy)).

## SES: plan Essentials o à la carte

Desde el 21 de julio de 2026, las cuentas nuevas de AWS (y las regiones sin uso de SES desde junio de 2025) parten en el **plan Essentials** de SES: **US$ 0,16 por 1.000 correos**, que incluye las herramientas de entregabilidad. La modalidad **à la carte** sigue disponible a **US$ 0,10 por 1.000**, y se puede cambiar en cualquier momento. Para este proyecto, que envía un correo por pedido y no usa las herramientas de entregabilidad, à la carte es más barato:

""")
    partes.append(tabla(["Escenario", "Essentials (US$ 0,16 / 1.000)", "À la carte (US$ 0,10 / 1.000)", "Diferencia"], [
        ("Mes normal", d(r["normal"]), d(r["normal_alc"]), d(r["normal"] - r["normal_alc"])),
        ("Mes con Cyber", d(r["mes_cyber"]), d(r["mes_cyber_alc"]), d(r["mes_cyber"] - r["mes_cyber_alc"])),
    ]))
    partes.append(f"""

Las cifras de este documento usan Essentials, porque es lo que recibe una cuenta nueva sin cambiar nada.

## Costo por pedido, servicio por servicio

""")
    partes.append(tabla(["Servicio", "Uso por pedido", "Precio de lista", "Costo por pedido"],
                        [(s, u, p, usd(c, 6)) for s, u, p, c in filas_pp]
                        + [("**Total**", "", "", f"**≈ {usd(total_pp, 5)}**")]))
    partes.append(f"""

**Lambda: {inv} invocaciones por pedido.** `recibir-pedido`, 2 de `stock` (reservar y vender), 2 de `pago` (autorizar y cobrar), `notificacion`, los 2 `GET /pedidos/{{id}}` que atiende `consultar-pedido` y 1 de `exportar-eventos`. El detalle de duración de cada una está en `scripts/costos.py`.

**Step Functions es el {sfn_pct:.0f} % del costo** y SES el {ses_pct:.0f} %. Lo de Step Functions es el precio de ejecutar cada paso una sola vez y guardar el historial de cada pedido. Si hubiera que bajar costos, el primer candidato es Step Functions Express, a cambio de perder esas dos garantías.

## Mes normal ({n(PEDIDOS_MES)} pedidos), servicio por servicio

""")
    partes.append(tabla(["Servicio", "Costo al mes"], [(s, d(c)) for s, c in filas_mes] + [("**Total**", f"**≈ {d(total_mes)}**")]))
    partes.append(f"""

## Capa analítica

La analítica está fuera del flujo de pedidos y cuesta poco:

- **`exportar-eventos` se invoca solo para los estados finales.** El filtro del event source mapping deja pasar únicamente CONFIRMADO y RECHAZADO, así que hay 1 invocación por pedido y no 4 o 5 (una por cada cambio de estado). Los registros filtrados no se cobran, y leer el Stream desde Lambda tampoco.
- **S3:** 1 PUT por pedido ({d(PEDIDOS_MES * P['s3_put'])} al mes) y unos {str(KB_LAKE_POR_PEDIDO).replace('.', ',')} KB por pedido. Un año de pedidos ocupa ~{str(round(PEDIDOS_MES * KB_LAKE_POR_PEDIDO * KB * MESES_HISTORIA / GB, 2)).replace('.', ',')} GB ({d(lake)} al mes). Los resultados de Athena se borran a los 7 días.
- **Athena:** US$ 5 por TB escaneado, con un mínimo de 10 MB por consulta. Con {n(CONSULTAS_ATHENA_MES)} consultas al mes que leen un mes de datos (~{PEDIDOS_MES * KB_LAKE_POR_PEDIDO * KB / MB:.0f} MB cada una): {d(athena)} al mes. El workgroup tiene un tope de 1 GB por consulta. Si el volumen creciera, convertir el lake a Parquet bajaría el escaneo en un 80 % a 90 %.
- **Glue Data Catalog:** 2 objetos (base y tabla; las particiones se proyectan y no se guardan) y ~{SOLICITUDES_GLUE_POR_CONSULTA} solicitudes por consulta: {d(glue)} al mes. De hecho, queda dentro del primer millón de objetos y de solicitudes, que es gratis.

## Logs: la retención de {RETENCION_LOGS_DIAS} días acota el almacenamiento

Cada función tiene su log group con `retention_in_days = {RETENCION_LOGS_DIAS}`. Sin retención, los logs se guardan para siempre y su costo crece cada mes:

""")
    partes.append(tabla(["Almacenamiento de logs", "GB guardados", "Costo al mes"], [
        (f"Con retención de {RETENCION_LOGS_DIAS} días (estable)", f"{gb_con:.2f}".replace(".", ","), d(logs_con)),
        (f"Sin retención, después de {MESES_HISTORIA} meses (y sigue creciendo)", f"{gb_sin:.2f}".replace(".", ","), d(logs_sin)),
    ]))
    partes.append(f"""

La ingesta (US$ 0,50 por GB) se paga igual en los dos casos; la retención solo acota lo que queda guardado.

## Cyber (3 días, {n(PEDIDOS_CYBER)} pedidos)

""")
    partes.append(tabla(["Concepto", "Costo"], [(s, d(c)) for s, c in filas_cy] + [("**Total de los 3 días**", f"**≈ {d(total_cy)}**")]))
    partes.append("\n\n")
    partes.append(tabla(["Escenario", "Costo"], [
        ("Mes normal", d(r["normal"])),
        ("3 días de Cyber", d(r["cyber"])),
        ("**Mes con Cyber**", f"**≈ {d(r['mes_cyber'])}**"),
    ]))
    partes.append(f"""

### Sobrecosto de los reintentos en un Cyber

En Step Functions Standard **cada reintento cuenta como una transición de estado**. Si en el Cyber la pasarela se satura y el techo de `pago` hace que el {PORC_PEDIDOS_CON_REINTENTOS * 100:.0f} % de los pedidos necesite {REINTENTOS_EXTRA} reintentos extra, son {n(trans)} transiciones adicionales: **{d(extra)}** más en los 3 días ({f"{extra / r['cyber'] * 100:.1f}".replace(".", ",")} % del Cyber). Las invocaciones de Lambda que se rechazan por throttling no se cobran. Es un costo bajo comparado con la alternativa, que sería rechazar esas ventas.

Los precios pueden cambiar. Para un cálculo actualizado, usa la [calculadora de AWS](https://calculator.aws/).
""")
    return "".join(partes)


def resumen_readme():
    r = resumen()
    return (f"En AWS real, un pedido cuesta unos **{usd(r['pedido'], 5)}**. Un mes normal de "
            f"{n(PEDIDOS_MES)} pedidos sale **≈ {usd(r['normal'])}**, un Cyber de 3 días con {n(PEDIDOS_CYBER)} pedidos "
            f"**≈ {usd(r['cyber'])}** y un mes con Cyber **≈ {usd(r['mes_cyber'])}**, con SES en el plan Essentials que "
            f"reciben las cuentas nuevas (con SES à la carte: {usd(r['normal_alc'])} y {usd(r['mes_cyber_alc'])}). "
            f"La demo en AWS cuesta prácticamente cero si se hace `terraform destroy` al terminar. "
            f"El detalle por servicio y los supuestos están en [COSTOS.md](COSTOS.md); las cifras salen de "
            f"`scripts/costos.py`.")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if "--escribir" in sys.argv:
        with open(os.path.join(raiz, "COSTOS.md"), "w", encoding="utf-8", newline="\n") as f:
            f.write(costos_md())
        ruta = os.path.join(raiz, "README.md")
        readme = open(ruta, encoding="utf-8").read()
        nuevo, n = re.subn(r"(<!-- costos:inicio -->\n).*?(\n<!-- costos:fin -->)",
                           lambda m: m.group(1) + resumen_readme() + m.group(2), readme, flags=re.S)
        if n != 1:
            sys.exit("README.md no tiene los marcadores <!-- costos:inicio --> y <!-- costos:fin -->")
        with open(ruta, "w", encoding="utf-8", newline="\n") as f:
            f.write(nuevo)
        print("COSTOS.md y el resumen del README actualizados.")
    else:
        print(costos_md())
        print("\n--- Resumen para el README ---\n" + resumen_readme())
