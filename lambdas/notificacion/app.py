"""notificacion: correo al cliente (SES) y aviso de venta al webhook de la tienda.

Si WEBHOOK_URL esta vacio (demo local), el aviso a la tienda solo se registra en el log.
El email del cliente no viene en la entrada del coordinador: se lee de la tabla pedidos,
para que no quede en el historial de Step Functions.
"""
import hashlib
import hmac
import json
import os
import urllib.request

import boto3

ses = boto3.client("ses")
tabla_pedidos = boto3.resource("dynamodb").Table(os.environ["TABLA_PEDIDOS"])
REMITENTE = os.environ["REMITENTE"]
WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "")
_secreto = None


def _secreto_webhook():
    global _secreto
    if _secreto is None:
        ssm = boto3.client("ssm")
        _secreto = ssm.get_parameter(Name=os.environ["PARAM_SECRETO_WEBHOOK"], WithDecryption=True)["Parameter"]["Value"]
    return _secreto


def _correo(destino, asunto, texto):
    ses.send_email(
        Source=REMITENTE,
        Destination={"ToAddresses": [destino]},
        Message={"Subject": {"Data": asunto}, "Body": {"Text": {"Data": texto}}},
    )


def _avisar_tienda(evento):
    cuerpo = json.dumps(evento).encode()
    firma = hmac.new(_secreto_webhook().encode(), cuerpo, hashlib.sha256).hexdigest()
    if not WEBHOOK_URL:
        print(f"[webhook simulado] venta avisada a la tienda: {evento} firma={firma[:12]}...")
        return
    req = urllib.request.Request(
        WEBHOOK_URL, data=cuerpo, method="POST",
        headers={"Content-Type": "application/json", "X-Firma": firma},
    )
    urllib.request.urlopen(req, timeout=5)


def _email_cliente(id_pedido):
    item = tabla_pedidos.get_item(Key={"idPedido": id_pedido}, ProjectionExpression="emailCliente").get("Item")
    if not item or not item.get("emailCliente"):
        raise ValueError(f"El pedido {id_pedido} no tiene email de cliente")
    return item["emailCliente"]


def handler(event, context):
    id_pedido = event["idPedido"]
    email = _email_cliente(id_pedido)
    if event["tipo"] == "confirmado":
        _correo(email, f"Tu pedido {id_pedido} esta confirmado",
                f"Recibimos tu pago por ${event['monto']}. Gracias por tu compra.")
        _avisar_tienda({"idPedido": id_pedido, "tienda": event["tienda"], "items": event["items"]})
    else:
        _correo(email, f"No pudimos completar tu pedido {id_pedido}",
                f"Tu pedido no se pudo procesar ({event.get('motivo', 'sin detalle')}). No se hizo ningun cobro.")
    return {"notificado": True}
