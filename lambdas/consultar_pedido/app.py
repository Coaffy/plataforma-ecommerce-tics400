"""consultar-pedido: GET /pedidos/{id}. Lee la tabla pedidos, nunca el coordinador.

En AWS real esta ruta puede ser una integracion directa de API Gateway con
DynamoDB (sin Lambda). Ministack no emula esa integracion, por eso en la demo
local la atiende esta Lambda minima.
"""
import json
import os
from decimal import Decimal

import boto3

tabla = boto3.resource("dynamodb").Table(os.environ["TABLA_PEDIDOS"])


def _json(o):
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else float(o)
    raise TypeError


def handler(event, context):
    id_pedido = (event.get("pathParameters") or {}).get("id")
    item = tabla.get_item(Key={"idPedido": id_pedido}).get("Item") if id_pedido else None
    if not item:
        return {"statusCode": 404, "headers": {"Content-Type": "application/json"},
                "body": json.dumps({"error": "pedido no encontrado", "idPedido": id_pedido})}
    item.pop("emailCliente", None)  # no exponer PII en la consulta
    return {"statusCode": 200, "headers": {"Content-Type": "application/json"},
            "body": json.dumps(item, default=_json, ensure_ascii=False)}
