"""stock: reservar, vender y liberar unidades en la tabla stock.

Todas las escrituras son condicionales y van en una transaccion: o se
reservan todos los items del pedido, o ninguno.

Si la transaccion se cancela, se distingue el motivo:
  - ConditionalCheckFailed al reservar -> SinStock (definitivo: se rechaza el pedido).
  - TransactionConflict, ThrottlingError o ProvisionedThroughputExceeded
    -> StockOcupado (transitorio: el coordinador reintenta con backoff y jitter).
En un Cyber muchos pedidos compiten por el mismo SKU; un conflicto no
significa que falte stock y no debe rechazar la venta.
"""
import os

import boto3
from botocore.exceptions import ClientError

TABLA_STOCK = os.environ["TABLA_STOCK"]
ddb = boto3.client("dynamodb")


class SinStock(Exception):
    """Algun item no tiene unidades disponibles."""


class StockOcupado(Exception):
    """Conflicto o limite transitorio de DynamoDB; el coordinador reintenta."""


# Codigos de CancellationReasons que indican un problema transitorio.
MOTIVOS_TRANSITORIOS = {"TransactionConflict", "ThrottlingError", "ProvisionedThroughputExceeded"}
# Errores de toda la llamada (no de un item) que tambien son transitorios.
ERRORES_TRANSITORIOS = {
    "TransactionConflictException", "TransactionInProgressException", "ThrottlingException",
    "ProvisionedThroughputExceededException", "RequestLimitExceeded",
}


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
        _clasificar(e, accion, items)
    return {"accion": accion, "items": len(items), "ok": True}


def _clasificar(e, accion, items):
    """Convierte el error de DynamoDB en SinStock, StockOcupado o un error definitivo."""
    code = e.response["Error"]["Code"]
    if code in ERRORES_TRANSITORIOS:
        raise StockOcupado(f"DynamoDB ocupado ({code}) al {accion}") from None
    if code == "TransactionCanceledException":
        motivos = [r.get("Code", "None") for r in e.response.get("CancellationReasons", [])]
        sin_unidades = [it["sku"] for it, m in zip(items, motivos) if m == "ConditionalCheckFailed"]
        if sin_unidades and accion == "reservar":
            raise SinStock(f"No hay unidades suficientes para: {', '.join(sin_unidades)}") from None
        if MOTIVOS_TRANSITORIOS.intersection(motivos):
            raise StockOcupado(f"Transaccion en conflicto al {accion}: {motivos}") from None
        if not motivos and accion == "reservar":  # sin detalle: se asume falta de stock
            raise SinStock("No hay unidades suficientes") from None
        raise RuntimeError(f"No se pudo {accion}: {motivos or code}") from None
    if code == "ConditionalCheckFailedException" and accion == "reservar":
        raise SinStock("No hay unidades suficientes") from None
    raise e
