"""sync-stock: unico consumidor de cola-sync-stock.

Recibe dos tipos de mensaje:
  1. Evento de S3: la tienda subio un archivo de inventario (CSV: tienda,sku,fisico,version).
  2. Mensaje de PUT /stock/{sku}: un solo producto (JSON: tienda, sku, fisico, version).

Para cada producto: disponible = fisico - reservado. La version descarta
actualizaciones que llegan tarde o fuera de orden.
"""
import csv
import io
import json
import os
import urllib.parse

import boto3
from botocore.exceptions import ClientError

ddb = boto3.client("dynamodb")
s3 = boto3.client("s3")
TABLA_STOCK = os.environ["TABLA_STOCK"]


def _aplicar(tienda, sku, fisico, version):
    try:
        ddb.update_item(
            TableName=TABLA_STOCK,
            Key={"pk": {"S": f"{tienda}#{sku}"}},
            UpdateExpression=(
                "SET disponible = :fisico - if_not_exists(reservado, :cero), "
                "reservado = if_not_exists(reservado, :cero), "
                "versionTienda = :v, tienda = :t, sku = :s"
            ),
            ConditionExpression="attribute_not_exists(pk) OR versionTienda < :v",
            ExpressionAttributeValues={
                ":fisico": {"N": str(int(fisico))},
                ":cero": {"N": "0"},
                ":v": {"N": str(int(version))},
                ":t": {"S": tienda},
                ":s": {"S": sku},
            },
        )
        return "aplicado"
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return "descartado (version vieja)"
        raise


def _filas_de_s3(registro):
    bucket = registro["s3"]["bucket"]["name"]
    key = urllib.parse.unquote_plus(registro["s3"]["object"]["key"])
    contenido = s3.get_object(Bucket=bucket, Key=key)["Body"].read().decode("utf-8")
    print(f"Archivo de inventario recibido: s3://{bucket}/{key}")
    return list(csv.DictReader(io.StringIO(contenido)))


def handler(event, context):
    resumen = []
    for mensaje in event["Records"]:
        cuerpo = json.loads(mensaje["body"])
        if "Records" in cuerpo:  # evento de S3
            filas = [f for r in cuerpo["Records"] if r.get("eventSource") == "aws:s3" for f in _filas_de_s3(r)]
        elif cuerpo.get("Event") == "s3:TestEvent":
            continue
        else:  # PUT /stock/{sku}
            filas = [cuerpo]
        for f in filas:
            resultado = _aplicar(f["tienda"], f["sku"], f["fisico"], f["version"])
            resumen.append(f"{f['tienda']}#{f['sku']}: {resultado}")
    print("\n".join(resumen))
    return {"procesados": len(resumen)}
