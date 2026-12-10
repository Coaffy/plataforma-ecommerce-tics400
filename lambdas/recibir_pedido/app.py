"""recibir-pedido: valida el pedido, lo guarda PENDIENTE e inicia el coordinador.

Responde 202 al instante. Si la tienda reenvia el mismo pedido (misma
claveIdempotencia), devuelve el pedido existente y no crea otro.

La tienda del pedido sale de la API key, no del body: una tienda no puede
crear pedidos a nombre de otra. Si el body trae una tienda distinta, 403.
"""
import hashlib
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
# id de API key -> tienda (AWS). sha256(clave) -> tienda (solo Ministack, plan B: no entrega apiKeyId).
TIENDAS_POR_KEY_ID = json.loads(os.environ.get("TIENDAS_POR_KEY_ID") or "{}")
TIENDAS_POR_CLAVE_SHA256 = json.loads(os.environ.get("TIENDAS_POR_CLAVE_SHA256") or "{}")


def _respuesta(codigo, cuerpo):
    return {
        "statusCode": codigo,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(cuerpo, ensure_ascii=False),
    }


def _tienda_de_la_key(event):
    """Tienda duena de la API key con que llego la solicitud (API Gateway ya valido la key)."""
    identidad = (event.get("requestContext") or {}).get("identity") or {}
    key_id = identidad.get("apiKeyId")
    if key_id:
        return TIENDAS_POR_KEY_ID.get(key_id)
    if TIENDAS_POR_CLAVE_SHA256:  # plan B de Ministack
        headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
        clave = identidad.get("apiKey") or headers.get("x-api-key")
        if clave:
            return TIENDAS_POR_CLAVE_SHA256.get(hashlib.sha256(clave.encode()).hexdigest())
    return None


def _validar(pedido):
    errores = []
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

    tienda = _tienda_de_la_key(event)
    if not tienda:
        return _respuesta(403, {"error": "la API key no esta asociada a ninguna tienda"})
    if pedido.get("tienda") not in (None, tienda):
        return _respuesta(403, {"error": "la API key no corresponde a la tienda del pedido"})
    pedido["tienda"] = tienda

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

    # El email del cliente no viaja al coordinador (quedaria en el historial de Step Functions):
    # notificacion lo lee de la tabla. El token de pago si viaja: es de un solo uso, lo emite la
    # pasarela y nunca se guarda en la tabla (ver README, "Datos sensibles").
    entrada = {
        "idPedido": id_pedido,
        "tienda": pedido["tienda"],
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
