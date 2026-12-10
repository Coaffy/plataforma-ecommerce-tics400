"""recibir-pedido: valida el pedido, lo guarda PENDIENTE e inicia el coordinador.

Responde 202 al instante. Si la tienda reenvia el mismo pedido (misma
claveIdempotencia), devuelve el pedido existente y no crea otro.
"""
import json
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from botocore.exceptions import ClientError

dynamodb = boto3.resource("dynamodb")
sfn = boto3.client("stepfunctions")

TABLA_PEDIDOS = os.environ["TABLA_PEDIDOS"]
STATE_MACHINE_ARN = os.environ["STATE_MACHINE_ARN"]


def _respuesta(codigo, cuerpo):
    return {
        "statusCode": codigo,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(cuerpo, ensure_ascii=False),
    }


def _validar(pedido):
    errores = []
    if not pedido.get("tienda"):
        errores.append("falta 'tienda'")
    if not pedido.get("cliente", {}).get("email"):
        errores.append("falta 'cliente.email'")
    if not pedido.get("tokenPago"):
        errores.append("falta 'tokenPago'")
    items = pedido.get("items") or []
    if not items:
        errores.append("el pedido no tiene items")
    for i, item in enumerate(items):
        if not item.get("sku"):
            errores.append(f"items[{i}] sin sku")
        if int(item.get("cantidad", 0)) <= 0:
            errores.append(f"items[{i}] con cantidad invalida")
        if float(item.get("precio", -1)) < 0:
            errores.append(f"items[{i}] con precio invalido")
    return errores


def handler(event, context):
    try:
        pedido = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return _respuesta(400, {"error": "el cuerpo no es JSON valido"})

    errores = _validar(pedido)
    if errores:
        return _respuesta(400, {"error": "pedido invalido", "detalle": errores})

    clave = pedido.get("claveIdempotencia") or uuid.uuid4().hex[:12]
    id_pedido = f"{pedido['tienda']}-{clave}"
    ahora = datetime.now(timezone.utc).isoformat()
    items = [
        {"sku": it["sku"], "cantidad": int(it["cantidad"]), "precio": Decimal(str(it["precio"]))}
        for it in pedido["items"]
    ]
    monto = sum(it["cantidad"] * it["precio"] for it in items)

    tabla = dynamodb.Table(TABLA_PEDIDOS)
    try:
        tabla.put_item(
            Item={
                "idPedido": id_pedido,
                "tienda": pedido["tienda"],
                "emailCliente": pedido["cliente"]["email"],
                "items": items,
                "monto": monto,
                "estado": "PENDIENTE",
                "creado": ahora,
                "historial": [{"estado": "PENDIENTE", "t": ahora}],
            },
            ConditionExpression="attribute_not_exists(idPedido)",
        )
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            existente = tabla.get_item(Key={"idPedido": id_pedido}).get("Item", {})
            return _respuesta(202, {"idPedido": id_pedido, "estado": existente.get("estado"), "duplicado": True})
        raise

    # El token de pago viaja solo en la entrada del coordinador; nunca se guarda en la tabla.
    entrada = {
        "idPedido": id_pedido,
        "tienda": pedido["tienda"],
        "emailCliente": pedido["cliente"]["email"],
        "tokenPago": pedido["tokenPago"],
        "monto": str(monto),
        "items": [{"sku": it["sku"], "cantidad": it["cantidad"]} for it in items],
    }
    try:
        sfn.start_execution(stateMachineArn=STATE_MACHINE_ARN, name=id_pedido, input=json.dumps(entrada))
    except ClientError as e:
        if e.response["Error"]["Code"] != "ExecutionAlreadyExists":
            raise

    return _respuesta(202, {"idPedido": id_pedido, "estado": "PENDIENTE"})
