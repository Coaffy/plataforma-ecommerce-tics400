"""consultar-pedido: GET /pedidos/{id}. Lee la tabla pedidos, nunca el coordinador.

En AWS real esta ruta puede ser una integracion directa de API Gateway con
DynamoDB (sin Lambda). Ministack no emula esa integracion, por eso en la demo
local la atiende esta Lambda minima.

Una tienda solo ve sus propios pedidos: si el pedido es de otra tienda, responde 404.
"""
import hashlib
import json
import os
from decimal import Decimal

import boto3

tabla = boto3.resource("dynamodb").Table(os.environ["TABLA_PEDIDOS"])
TIENDAS_POR_KEY_ID = json.loads(os.environ.get("TIENDAS_POR_KEY_ID") or "{}")
TIENDAS_POR_CLAVE_SHA256 = json.loads(os.environ.get("TIENDAS_POR_CLAVE_SHA256") or "{}")


def _tienda_de_la_key(event):
    """Igual que en recibir-pedido: apiKeyId en AWS; sha256 del header x-api-key en Ministack."""
    identidad = (event.get("requestContext") or {}).get("identity") or {}
    if identidad.get("apiKeyId"):
        return TIENDAS_POR_KEY_ID.get(identidad["apiKeyId"])
    if TIENDAS_POR_CLAVE_SHA256:
        headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
        clave = identidad.get("apiKey") or headers.get("x-api-key")
        if clave:
            return TIENDAS_POR_CLAVE_SHA256.get(hashlib.sha256(clave.encode()).hexdigest())
    return None


def _json(o):
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else float(o)
    raise TypeError


def handler(event, context):
    id_pedido = (event.get("pathParameters") or {}).get("id")
    item = tabla.get_item(Key={"idPedido": id_pedido}).get("Item") if id_pedido else None
    if item and item.get("tienda") != _tienda_de_la_key(event):
        item = None  # pedido de otra tienda: se responde igual que si no existiera
    if not item:
        return {"statusCode": 404, "headers": {"Content-Type": "application/json"},
                "body": json.dumps({"error": "pedido no encontrado", "idPedido": id_pedido})}
    item.pop("emailCliente", None)  # no exponer PII en la consulta
    return {"statusCode": 200, "headers": {"Content-Type": "application/json"},
            "body": json.dumps(item, default=_json, ensure_ascii=False)}
