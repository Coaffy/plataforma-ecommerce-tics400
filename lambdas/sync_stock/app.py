"""sync-stock: unico consumidor de cola-sync-stock.

Recibe dos tipos de mensaje:
  1. Evento de S3: la tienda subio un archivo de inventario (CSV: tienda,sku,fisico,version)
     en s3://<bucket>/<tienda>/... Solo se aplican las filas de la tienda duena de la carpeta.
  2. Mensaje de PUT /stock/{sku}: un solo producto. El body solo aporta fisico y version;
     la tienda y el sku vienen en atributos que pone API Gateway (la API key y el path).

Para cada producto: disponible = fisico - reservado. La version descarta
actualizaciones que llegan tarde o fuera de orden. Si el stock fisico es menor
que lo ya reservado, disponible queda en 0 (nunca negativo) y se registra una
advertencia: las reservas en curso se respetan.

Cada fila se valida; una fila invalida se descarta con una advertencia (no se
reintenta, porque reintentar no la arregla). Si un mensaje falla por algo
transitorio o no se puede leer, se informa solo ese mensaje en
batchItemFailures (ReportBatchItemFailures): el resto del lote se confirma y
no vuelve a la cola ni a la DLQ.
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


def _validar(f):
    """Devuelve (tienda, sku, fisico, version) o None si la fila no es valida."""
    try:
        tienda, sku = str(f.get("tienda") or "").strip(), str(f.get("sku") or "").strip()
        fisico, version = int(str(f.get("fisico")).strip()), int(str(f.get("version")).strip())
    except (TypeError, ValueError):
        return None
    if not tienda or not sku or fisico < 0 or version < 1:
        return None
    return tienda, sku, fisico, version


def _aplicar(tienda, sku, fisico, version):
    clave = {"pk": {"S": f"{tienda}#{sku}"}}
    valores = {
        ":fisico": {"N": str(fisico)},
        ":cero": {"N": "0"},
        ":v": {"N": str(version)},
        ":t": {"S": tienda},
        ":s": {"S": sku},
    }
    try:
        # Caso normal: version nueva y el fisico alcanza para lo reservado.
        ddb.update_item(
            TableName=TABLA_STOCK, Key=clave,
            UpdateExpression=(
                "SET disponible = :fisico - if_not_exists(reservado, :cero), "
                "reservado = if_not_exists(reservado, :cero), "
                "versionTienda = :v, tienda = :t, sku = :s"
            ),
            ConditionExpression=("(attribute_not_exists(pk) OR versionTienda < :v) "
                                 "AND (attribute_not_exists(reservado) OR reservado <= :fisico)"),
            ExpressionAttributeValues=valores,
        )
        return "aplicado"
    except ClientError as e:
        if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
    try:
        # Version nueva, pero hay mas unidades reservadas que fisicas: disponible = 0.
        ddb.update_item(
            TableName=TABLA_STOCK, Key=clave,
            UpdateExpression="SET disponible = :cero, versionTienda = :v, tienda = :t, sku = :s",
            ConditionExpression="versionTienda < :v AND reservado > :fisico",
            ExpressionAttributeValues=valores,
        )
        print(f"ADVERTENCIA: {tienda}#{sku} tiene fisico {fisico} menor que lo reservado; disponible queda en 0")
        return "aplicado con disponible 0 (fisico < reservado)"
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


def _procesar(mensaje):
    cuerpo = json.loads(mensaje["body"])
    if "Records" in cuerpo:  # evento de S3
        filas = [f for r in cuerpo["Records"] if r.get("eventSource") == "aws:s3" for f in _filas_de_s3(r)]
    elif cuerpo.get("Event") == "s3:TestEvent":
        return []
    else:  # PUT /stock/{sku}
        filas = _fila_de_api(mensaje, cuerpo)
    resumen = []
    for f in filas:
        valida = _validar(f)
        if not valida:
            print(f"ADVERTENCIA: fila invalida, se descarta: {f}")
            resumen.append(f"{f.get('tienda')}#{f.get('sku')}: descartado (fila invalida)")
            continue
        resumen.append(f"{valida[0]}#{valida[1]}: {_aplicar(*valida)}")
    return resumen


def handler(event, context):
    resumen, fallidos = [], []
    for mensaje in event["Records"]:
        try:
            resumen.extend(_procesar(mensaje))
        except Exception as e:  # solo este mensaje vuelve a la cola (y a la DLQ si sigue fallando)
            print(f"ERROR en el mensaje {mensaje.get('messageId')}: {type(e).__name__}: {e}")
            fallidos.append({"itemIdentifier": mensaje["messageId"]})
    if resumen:
        print("\n".join(resumen))
    return {"batchItemFailures": fallidos}
