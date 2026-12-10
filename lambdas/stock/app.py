"""stock: reservar, vender y liberar unidades en la tabla stock.

Todas las escrituras son condicionales y van en una transaccion: o se
reservan todos los items del pedido, o ninguno.
"""
import os

import boto3
from botocore.exceptions import ClientError

TABLA_STOCK = os.environ["TABLA_STOCK"]
ddb = boto3.client("dynamodb")


class SinStock(Exception):
    """Algun item no tiene unidades disponibles."""


def _pk(tienda, sku):
    return {"pk": {"S": f"{tienda}#{sku}"}}


def _operacion(accion, tienda, item):
    n = {":n": {"N": str(int(item["cantidad"]))}}
    if accion == "reservar":
        expr = "SET disponible = disponible - :n, reservado = reservado + :n"
        cond = "disponible >= :n"
    elif accion == "vender":
        expr = "SET reservado = reservado - :n, vendido = if_not_exists(vendido, :cero) + :n"
        cond = "reservado >= :n"
        n[":cero"] = {"N": "0"}
    elif accion == "liberar":
        expr = "SET disponible = disponible + :n, reservado = reservado - :n"
        cond = "reservado >= :n"
    else:
        raise ValueError(f"accion desconocida: {accion}")
    return {
        "Update": {
            "TableName": TABLA_STOCK,
            "Key": _pk(tienda, item["sku"]),
            "UpdateExpression": expr,
            "ConditionExpression": cond,
            "ExpressionAttributeValues": n,
        }
    }


def handler(event, context):
    accion = event["accion"]
    tienda = event["tienda"]
    items = event["items"]
    try:
        ddb.transact_write_items(TransactItems=[_operacion(accion, tienda, it) for it in items])
    except ClientError as e:
        code = e.response["Error"]["Code"]
        if code in ("TransactionCanceledException", "ConditionalCheckFailedException"):
            if accion == "reservar":
                skus = ", ".join(it["sku"] for it in items)
                raise SinStock(f"No hay unidades suficientes para: {skus}") from None
            raise RuntimeError(f"No se pudo {accion}: {code}") from None
        raise
    return {"accion": accion, "items": len(items), "ok": True}
