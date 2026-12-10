"""Consulta analitica via Athena sobre el data lake (capa 5).

La usan demo.py y panel.py. Nunca lee la tabla operativa pedidos: consulta
los archivos que exportar-eventos deja en el lake, a traves del catalogo de Glue.

Si existe el rol rol-analista, lo asume primero: ese rol solo tiene permisos
de Athena en su workgroup, Glue de lectura y lectura del lake.
"""
import os
import time

import boto3

WORKGROUP = os.environ.get("ATHENA_WORKGROUP", "analitica-pedidos")
BASE = os.environ.get("GLUE_DATABASE", "analitica_pedidos")
# En Ministack el rol tiene un ARN conocido; en AWS real se pasa por variable de entorno.
ROL_ANALISTA = os.environ.get("ROL_ANALISTA_ARN") or (
    "" if os.environ.get("USAR_AWS_REAL") == "1" else "arn:aws:iam::000000000000:role/rol-analista")

CONSULTAS = {
    "resumen": """
        SELECT count(*) AS total,
               sum(CASE WHEN estado = 'CONFIRMADO' THEN 1 ELSE 0 END) AS confirmados,
               sum(CASE WHEN estado = 'CONFIRMADO' THEN monto ELSE 0 END) AS ingresos,
               avg(CASE WHEN estado = 'CONFIRMADO' THEN monto END) AS ticket,
               avg(CASE WHEN estado = 'CONFIRMADO' THEN tiempoprocesoms END) AS tiempo_ms
        FROM pedidos""",
    "por_estado": """
        SELECT estado, count(*) AS pedidos
        FROM pedidos GROUP BY estado ORDER BY pedidos DESC""",
    "unidades": """
        SELECT it.sku AS sku, sum(it.cantidad) AS unidades
        FROM pedidos CROSS JOIN UNNEST(items) AS t(it)
        WHERE estado = 'CONFIRMADO'
        GROUP BY it.sku ORDER BY unidades DESC""",
    "motivos": """
        SELECT motivo, count(*) AS pedidos
        FROM pedidos WHERE estado = 'RECHAZADO'
        GROUP BY motivo ORDER BY pedidos DESC""",
}


def _cliente_athena(aws):
    """Cliente de Athena con las credenciales de rol-analista, si se puede asumir."""
    if ROL_ANALISTA:
        try:
            cred = boto3.client("sts", **aws).assume_role(
                RoleArn=ROL_ANALISTA, RoleSessionName="analista-demo")["Credentials"]
            opciones = {k: v for k, v in aws.items() if k in ("endpoint_url", "region_name")}
            return boto3.client("athena", aws_access_key_id=cred["AccessKeyId"],
                                aws_secret_access_key=cred["SecretAccessKey"],
                                aws_session_token=cred["SessionToken"], **opciones), "rol-analista"
        except Exception as e:
            print(f"  (no se pudo asumir {ROL_ANALISTA}: {e}; se usan las credenciales actuales)")
    return boto3.client("athena", **aws), "credenciales actuales"


def _ejecutar(athena, sql):
    qid = athena.start_query_execution(
        QueryString=sql, WorkGroup=WORKGROUP,
        QueryExecutionContext={"Database": BASE})["QueryExecutionId"]
    while True:
        ej = athena.get_query_execution(QueryExecutionId=qid)["QueryExecution"]
        estado = ej["Status"]["State"]
        if estado in ("SUCCEEDED", "FAILED", "CANCELLED"):
            break
        time.sleep(0.4)
    if estado != "SUCCEEDED":
        raise RuntimeError(f"Athena {estado}: {ej['Status'].get('StateChangeReason', '')}")
    filas = athena.get_query_results(QueryExecutionId=qid)["ResultSet"]["Rows"]
    cab = [c.get("VarCharValue") for c in filas[0]["Data"]]
    datos = [dict(zip(cab, [c.get("VarCharValue") for c in f["Data"]])) for f in filas[1:]]
    escaneado = ej.get("Statistics", {}).get("DataScannedInBytes", 0)
    return datos, qid, escaneado


def _num(v, tipo=float):
    try:
        return tipo(float(v))
    except (TypeError, ValueError):
        return None


def consultar(aws):
    """Corre las consultas y devuelve un diccionario listo para mostrar."""
    athena, identidad = _cliente_athena(aws)
    t0 = time.time()
    res, ids, bytes_total = {}, [], 0
    for nombre, sql in CONSULTAS.items():
        res[nombre], qid, b = _ejecutar(athena, sql)
        ids.append(qid)
        bytes_total += b or 0
    r = res["resumen"][0] if res["resumen"] else {}
    total = _num(r.get("total"), int) or 0
    return {
        "total": total,
        "confirmados": _num(r.get("confirmados"), int) or 0,
        "ingresos": _num(r.get("ingresos")) or 0,
        "ticket": _num(r.get("ticket")) or 0,
        "tiempoMs": _num(r.get("tiempo_ms"), int),
        "porEstado": {f["estado"]: _num(f["pedidos"], int) for f in res["por_estado"]},
        "unidades": {f["sku"]: _num(f["unidades"], int) for f in res["unidades"]},
        "motivos": {(f["motivo"] or "?"): _num(f["pedidos"], int) for f in res["motivos"]},
        "consulta": {
            "motor": f"Athena · workgroup {WORKGROUP} · base {BASE}",
            "identidad": identidad,
            "ms": int((time.time() - t0) * 1000),
            "bytesEscaneados": bytes_total,
            "ids": ids,
            "sql": CONSULTAS["unidades"].strip(),
        },
    }
