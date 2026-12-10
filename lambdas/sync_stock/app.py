"""sync-stock: unico consumidor de cola-sync-stock.

Recibe dos tipos de mensaje:
  1. Evento de S3: la tienda subio un archivo de inventario (CSV: tienda,sku,fisico,version)
     en s3://<bucket>/<tienda>/... Solo se aplican las filas de la tienda duena de la carpeta.
  2. Mensaje de PUT /stock/{sku}: un solo producto. El body solo aporta fisico y version;
     la tienda y el sku vienen en atributos que pone API Gateway (la API key y el path).

Para cada producto: disponible = fisico - reservado. La version descarta
actualizaciones que llegan tarde o fuera de orden.
"""
import csv
import hashlib
import io
import json
import os
import urllib.parse

import boto3
from botocore.exceptions import ClientError

ddb = boto3.client("dynamodb")
s3 = boto3.client("s3")
TABLA_STOCK = os.environ["TABLA_STOCK"]
TIENDAS_POR_KEY_ID = json.loads(os.environ.get("TIENDAS_POR_KEY_ID") or "{}")
TIENDAS_POR_CLAVE_SHA256 = json.loads(os.environ.get("TIENDAS_POR_CLAVE_SHA256") or "{}")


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
    duena = key.split("/", 1)[0] if "/" in key else None
    filas = []
    for f in csv.DictReader(io.StringIO(contenido)):
        if f.get("tienda") != duena:
            print(f"ADVERTENCIA: fila de {f.get('tienda')} en la carpeta de {duena}: se descarta")
            continue
        filas.append(f)
    return filas


def _atributo(mensaje, nombre):
    return ((mensaje.get("messageAttributes") or {}).get(nombre) or {}).get("stringValue") or ""


def _tienda_del_mensaje(mensaje):
    """Tienda de la API key que valido API Gateway (apiKeyId en AWS; sha256 de la key en Ministack)."""
    key_id = _atributo(mensaje, "apiKeyId").removeprefix("id:")
    if key_id:
        return TIENDAS_POR_KEY_ID.get(key_id)
    clave = _atributo(mensaje, "claveApi")
    if clave and TIENDAS_POR_CLAVE_SHA256:
        return TIENDAS_POR_CLAVE_SHA256.get(hashlib.sha256(clave.encode()).hexdigest())
    return None


def _fila_de_api(mensaje, cuerpo):
    tienda, sku = _tienda_del_mensaje(mensaje), _atributo(mensaje, "sku")
    if not tienda or not sku:
        print("ADVERTENCIA: PUT /stock sin tienda o sku resolubles: se descarta")
        return []
    if cuerpo.get("tienda") not in (None, tienda) or cuerpo.get("sku") not in (None, sku):
        print(f"ADVERTENCIA: el body dice {cuerpo.get('tienda')}#{cuerpo.get('sku')}, "
              f"pero la key es de {tienda} y el path es {sku}: se usa la key y el path")
    return [{"tienda": tienda, "sku": sku, "fisico": cuerpo.get("fisico"), "version": cuerpo.get("version")}]


def handler(event, context):
    resumen = []
    for mensaje in event["Records"]:
        cuerpo = json.loads(mensaje["body"])
        if "Records" in cuerpo:  # evento de S3
            filas = [f for r in cuerpo["Records"] if r.get("eventSource") == "aws:s3" for f in _filas_de_s3(r)]
        elif cuerpo.get("Event") == "s3:TestEvent":
            continue
        else:  # PUT /stock/{sku}
            filas = _fila_de_api(mensaje, cuerpo)
        for f in filas:
            resultado = _aplicar(f["tienda"], f["sku"], f["fisico"], f["version"])
            resumen.append(f"{f['tienda']}#{f['sku']}: {resultado}")
    print("\n".join(resumen))
    return {"procesados": len(resumen)}
