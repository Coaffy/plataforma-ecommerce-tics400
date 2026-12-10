"""pago: habla con la pasarela de pago. Autoriza, cobra y anula.

En la demo la pasarela es simulada. El comportamiento depende del token:
  tok_aprobada  -> aprueba
  tok_rechazada -> la pasarela rechaza la tarjeta (PagoRechazado)
  tok_caida     -> la pasarela no responde (PasarelaNoDisponible, se reintenta)
Esta funcion no toca ninguna base de datos y nunca registra el token.
"""
import os
import time
import uuid

import boto3


class PagoRechazado(Exception):
    """La pasarela rechazo la tarjeta."""


class PasarelaNoDisponible(Exception):
    """La pasarela no respondio; el coordinador reintenta."""


MONTO_MAXIMO = float(os.environ.get("MONTO_MAXIMO", "2000000"))
# Latencia simulada de la pasarela (ms). Con el techo de concurrencia de pago,
# sirve para mostrar en la demo como se encolan los pedidos en un peak.
LATENCIA_MS = int(os.environ.get("LATENCIA_PASARELA_MS", "0"))
_clave = None


def _clave_pasarela():
    """Lee la clave de la pasarela desde Parameter Store (una vez por instancia)."""
    global _clave
    if _clave is None:
        ssm = boto3.client("ssm")
        _clave = ssm.get_parameter(Name=os.environ["PARAM_CLAVE_PASARELA"], WithDecryption=True)["Parameter"]["Value"]
    return _clave


def _pasarela(token, monto):
    _clave_pasarela()  # en produccion se envia en la llamada HTTPS a la pasarela
    if LATENCIA_MS:
        time.sleep(LATENCIA_MS / 1000)
    if token == "tok_caida":
        raise PasarelaNoDisponible("La pasarela no responde")
    if token == "tok_rechazada" or monto > MONTO_MAXIMO:
        raise PagoRechazado("La pasarela rechazo el pago")
    return "aut_" + uuid.uuid4().hex[:10]


def handler(event, context):
    accion = event["accion"]
    if accion == "autorizar":
        id_aut = _pasarela(event["tokenPago"], float(event["monto"]))
        print(f"Autorizado pedido {event['idPedido']} por {event['monto']}")
        return {"idAutorizacion": id_aut, "estado": "AUTORIZADO"}
    if accion == "cobrar":
        if LATENCIA_MS:
            time.sleep(LATENCIA_MS / 1000)
        print(f"Cobrada autorizacion {event['idAutorizacion']}")
        return {"idAutorizacion": event["idAutorizacion"], "estado": "COBRADO"}
    if accion == "anular":
        print(f"Anulada autorizacion {event.get('idAutorizacion')}")
        return {"idAutorizacion": event.get("idAutorizacion"), "estado": "ANULADO"}
    raise ValueError(f"accion desconocida: {accion}")
