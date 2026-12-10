"""exportar-eventos: copia cada pedido terminado al data lake (capa analitica).

La alimenta el DynamoDB Stream de la tabla pedidos. El filtro del event source
mapping deja pasar solo los registros cuyo estado es CONFIRMADO o RECHAZADO,
asi que esta funcion no se invoca por los estados intermedios.

Cada pedido se escribe como una linea JSON en:
    s3://<lake>/pedidos/fecha=YYYY-MM-DD/<idPedido>.json

La clave depende solo del pedido: si el Stream entrega el mismo registro dos
veces, el archivo se sobrescribe con el mismo contenido (idempotente).
No se exporta emailCliente ni ningun otro dato personal.
"""
import json
import os
from datetime import datetime
from decimal import Decimal

import boto3
from boto3.dynamodb.types import TypeDeserializer

s3 = boto3.client("s3")
BUCKET_LAKE = os.environ["BUCKET_LAKE"]
PREFIJO = os.environ.get("PREFIJO_LAKE", "pedidos")
ESTADOS_FINALES = ("CONFIRMADO", "RECHAZADO")
_des = TypeDeserializer()


def _plano(v):
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, list):
        return [_plano(x) for x in v]
    if isinstance(v, dict):
        return {k: _plano(x) for k, x in v.items()}
    return v


def _fecha(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def _registro_analitico(pedido):
    """Proyecta el pedido a las columnas del lake. Solo datos no personales."""
    estado = pedido["estado"]
    creado = pedido["creado"]
    marcas = {h["estado"]: h["t"] for h in pedido.get("historial", [])}
    fin = marcas.get(estado)
    tiempo_ms = int((_fecha(fin) - _fecha(creado)).total_seconds() * 1000) if fin else None
    return {
        "idPedido": pedido["idPedido"],
        "tienda": pedido["tienda"],
        "estado": estado,
        "motivo": pedido.get("motivo"),
        "monto": pedido["monto"],
        "items": [{"sku": it["sku"], "cantidad": it["cantidad"], "precio": it["precio"]}
                  for it in pedido.get("items", [])],
        "creado": creado,
        "confirmado": fin if estado == "CONFIRMADO" else None,
        "rechazado": fin if estado == "RECHAZADO" else None,
        "tiempoProcesoMs": tiempo_ms,
    }


def handler(event, context):
    fallidos = []
    for r in event.get("Records", []):
        try:
            imagen = (r.get("dynamodb") or {}).get("NewImage")
            if not imagen:
                continue
            pedido = _plano({k: _des.deserialize(v) for k, v in imagen.items()})
            if pedido.get("estado") not in ESTADOS_FINALES:  # el filtro ya lo hace; defensa extra
                continue
            fila = _registro_analitico(pedido)
            key = f"{PREFIJO}/fecha={fila['creado'][:10]}/{fila['idPedido']}.json"
            s3.put_object(Bucket=BUCKET_LAKE, Key=key, ContentType="application/json",
                          Body=(json.dumps(fila, ensure_ascii=False) + "\n").encode())
            print(f"Exportado {fila['idPedido']} ({fila['estado']}) a s3://{BUCKET_LAKE}/{key}")
        except Exception as e:  # se informa solo este registro; el resto del lote sigue
            print(f"No se pudo exportar el registro {r.get('dynamodb', {}).get('SequenceNumber')}: {e}")
            fallidos.append({"itemIdentifier": r.get("dynamodb", {}).get("SequenceNumber")})
    return {"batchItemFailures": fallidos}
