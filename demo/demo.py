"""Demo en vivo de la Plataforma E-Commerce sobre Ministack.

Uso (desde la carpeta demo):
    python demo.py salud                 Revisa que Ministack este arriba
    python demo.py inventario            Sube el CSV de inventario a S3 (S3 -> cola -> sync-stock -> DynamoDB)
    python demo.py pedido ok             Pedido que se confirma
    python demo.py pedido sin-stock      Pedido rechazado por falta de stock (no se toca el pago)
    python demo.py pedido rechazado      La pasarela rechaza la tarjeta (se libera el stock)
    python demo.py pedido caida          La pasarela no responde: 3 reintentos y compensacion
    python demo.py pedido duplicado      La tienda reenvia el mismo pedido: no se duplica
    python demo.py stock GORRO-007 10 2  PUT /stock/{sku}: la tienda informa stock fisico 10, version 2
    python demo.py correos               Correos que envio SES (solo Ministack)
    python demo.py analitica             Consulta analitica final sobre los datos de la demo
    python demo.py todo                  Corre toda la demo en orden, con pausas

Requiere: pip install boto3
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal

import boto3
from boto3.dynamodb.types import TypeDeserializer

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ENDPOINT = os.environ.get("MINISTACK_URL", "http://localhost:4566")
API_URL = os.environ.get("API_URL", f"{ENDPOINT}/_aws/execute-api/ecommerce/demo")
API_KEY = os.environ.get("API_KEY", "clave-tienda-demo-123")
BUCKET = os.environ.get("BUCKET_INVENTARIO", "inventario-tiendas")
TIENDA = "tienda-demo"
AQUI = os.path.dirname(os.path.abspath(__file__))

AWS = dict(endpoint_url=ENDPOINT, region_name="us-east-1", aws_access_key_id="test", aws_secret_access_key="test")
if os.environ.get("USAR_AWS_REAL") == "1":
    AWS = {}


def cliente(servicio):
    return boto3.client(servicio, **AWS)


def titulo(texto):
    print("\n" + "=" * 70 + f"\n  {texto}\n" + "=" * 70)


def api(metodo, ruta, cuerpo=None):
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request(API_URL + ruta, data=datos, method=metodo,
                                 headers={"Content-Type": "application/json", "x-api-key": API_KEY})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        cuerpo = e.read()
        try:
            return e.code, json.loads(cuerpo)
        except ValueError:
            return e.code, {"respuesta": cuerpo.decode(errors="replace")}


def pesos(n):
    return "$" + f"{int(n):,}".replace(",", ".")


def mostrar_stock():
    items = cliente("dynamodb").scan(TableName="stock").get("Items", [])
    print(f"\n  {'producto':<28}{'disponible':>11}{'reservado':>11}{'vendido':>9}{'version':>9}")
    for it in sorted(items, key=lambda x: x["pk"]["S"]):
        print(f"  {it['pk']['S']:<28}{it['disponible']['N']:>11}{it['reservado']['N']:>11}"
              f"{it.get('vendido', {}).get('N', '0'):>9}{it.get('versionTienda', {}).get('N', '-'):>9}")


# ---------------------------------------------------------------- comandos

def salud():
    titulo("Ministack")
    try:
        with urllib.request.urlopen(f"{ENDPOINT}/_ministack/health", timeout=5) as r:
            servicios = json.loads(r.read())["services"]
        for s in ["apigateway", "lambda", "states", "dynamodb", "s3", "sqs", "ses", "ssm"]:
            print(f"  {s:<15}{servicios.get(s, '?')}")
    except Exception as e:
        print(f"  Ministack no responde en {ENDPOINT}: {e}")
        print("  Levantalo con: docker compose up -d")
        sys.exit(1)


def inventario(archivo=None):
    archivo = archivo or os.path.join(AQUI, "datos", "inventario.csv")
    titulo("1. La tienda sube su inventario a S3")
    key = f"{TIENDA}/inventario-{int(time.time())}.csv"
    cliente("s3").upload_file(archivo, BUCKET, key)
    print(f"  Archivo subido: s3://{BUCKET}/{key}")
    print("  S3 genera el evento -> cola-sync-stock -> sync-stock -> tabla stock ...")
    time.sleep(6)
    mostrar_stock()


CASOS = {
    "ok": ([{"sku": "POLERA-001", "cantidad": 2, "precio": 12990},
            {"sku": "ZAPATILLA-042", "cantidad": 1, "precio": 49990}], "tok_aprobada"),
    "sin-stock": ([{"sku": "GORRO-007", "cantidad": 50, "precio": 9990}], "tok_aprobada"),
    "rechazado": ([{"sku": "POLERA-001", "cantidad": 1, "precio": 12990}], "tok_rechazada"),
    "caida": ([{"sku": "ZAPATILLA-042", "cantidad": 1, "precio": 49990}], "tok_caida"),
    "duplicado": ([{"sku": "POLERA-001", "cantidad": 1, "precio": 12990}], "tok_aprobada"),
}


def pedido(caso="ok"):
    if caso not in CASOS:
        print(f"Caso desconocido. Usa uno de: {', '.join(CASOS)}")
        sys.exit(1)
    items, token = CASOS[caso]
    cuerpo = {
        "tienda": TIENDA,
        "claveIdempotencia": f"{caso}-{int(time.time())}",
        "cliente": {"email": "cliente@ejemplo.cl"},
        "tokenPago": token,
        "items": items,
    }
    titulo(f"Pedido: {caso}")
    t0 = time.time()
    codigo, resp = api("POST", "/pedidos", cuerpo)
    print(f"  POST /pedidos -> {codigo} en {int((time.time() - t0) * 1000)} ms  {resp}")
    if caso == "duplicado":
        codigo, resp2 = api("POST", "/pedidos", cuerpo)
        print(f"  La tienda reenvia el mismo pedido -> {codigo}  {resp2}")
    if codigo != 202:
        return
    id_pedido = resp["idPedido"]
    print(f"\n  GET /pedidos/{id_pedido} mientras el coordinador trabaja:")
    ultimo = None
    for _ in range(40):
        _, estado = api("GET", f"/pedidos/{id_pedido}")
        if estado.get("estado") != ultimo:
            ultimo = estado.get("estado")
            print(f"    -> {ultimo}")
        if ultimo in ("CONFIRMADO", "RECHAZADO"):
            break
        time.sleep(0.5)
    print("\n  Historial guardado en la tabla pedidos:")
    for h in estado.get("historial", []):
        print(f"    {h['t']}  {h['estado']}")
    if estado.get("motivo"):
        print(f"  Motivo: {estado['motivo']}")
    mostrar_stock()


def stock(sku, fisico, version):
    titulo(f"PUT /stock/{sku}: la tienda informa su stock fisico")
    codigo, resp = api("PUT", f"/stock/{sku}",
                       {"tienda": TIENDA, "sku": sku, "fisico": int(fisico), "version": int(version)})
    print(f"  PUT -> {codigo}  {resp}")
    time.sleep(4)
    mostrar_stock()


def correos():
    titulo("Correos enviados por SES (Ministack no los envia de verdad: los guarda)")
    with urllib.request.urlopen(f"{ENDPOINT}/_ministack/ses/messages", timeout=5) as r:
        datos = json.loads(r.read())["messages"]
    for mensajes in datos.values():
        for m in mensajes[-10:]:
            print(f"  Para {m['To'][0]:<22} {m['Subject']}")


def analitica():
    titulo("Consulta analitica sobre los datos de la demo")
    paginas = cliente("dynamodb").get_paginator("scan").paginate(TableName="pedidos")
    tipos = TypeDeserializer()
    pedidos = [{k: tipos.deserialize(v) for k, v in it.items()} for p in paginas for it in p.get("Items", [])]
    if not pedidos:
        print("  Aun no hay pedidos.")
        return

    por_estado = Counter(p["estado"] for p in pedidos)
    confirmados = [p for p in pedidos if p["estado"] == "CONFIRMADO"]
    ingresos = sum(Decimal(p["monto"]) for p in confirmados)
    unidades = defaultdict(int)
    for p in confirmados:
        for it in p["items"]:
            unidades[it["sku"]] += int(it["cantidad"])
    motivos = Counter(p.get("motivo", "?") for p in pedidos if p["estado"] == "RECHAZADO")

    tiempos = []
    for p in confirmados:
        h = {x["estado"]: x["t"] for x in p.get("historial", [])}
        if "PENDIENTE" in h and "CONFIRMADO" in h:
            ini = datetime.fromisoformat(h["PENDIENTE"].replace("Z", "+00:00"))
            fin = datetime.fromisoformat(h["CONFIRMADO"].replace("Z", "+00:00"))
            tiempos.append((fin - ini).total_seconds() * 1000)

    total = len(pedidos)
    print(f"\n  Pedidos totales: {total}")
    for estado, n in por_estado.most_common():
        print(f"    {estado:<18}{n:>4}  ({n * 100 // total}%)")
    print(f"\n  Ingresos confirmados: {pesos(ingresos)}")
    if confirmados:
        print(f"  Ticket promedio:      {pesos(ingresos / len(confirmados))}")
    if tiempos:
        print(f"  Tiempo promedio de PENDIENTE a CONFIRMADO: {int(sum(tiempos) / len(tiempos))} ms")
    print("\n  Unidades vendidas por producto:")
    for sku, n in sorted(unidades.items(), key=lambda x: -x[1]):
        print(f"    {sku:<18}{n:>4}")
    if motivos:
        print("\n  Motivos de rechazo:")
        for m, n in motivos.most_common():
            print(f"    {m:<24}{n:>4}")
    print("\n  Stock actual:")
    mostrar_stock()


def todo():
    pasos = [
        ("salud", salud, []),
        ("inventario", inventario, []),
        ("pedido ok", pedido, ["ok"]),
        ("pedido sin-stock", pedido, ["sin-stock"]),
        ("pedido rechazado", pedido, ["rechazado"]),
        ("pedido caida", pedido, ["caida"]),
        ("pedido duplicado", pedido, ["duplicado"]),
        ("stock GORRO-007 10 2", stock, ["GORRO-007", 10, 2]),
        ("correos", correos, []),
        ("analitica", analitica, []),
    ]
    for nombre, fn, args in pasos:
        input(f"\n[Enter] para: {nombre} ")
        fn(*args)


if __name__ == "__main__":
    comandos = {"salud": salud, "inventario": inventario, "pedido": pedido, "stock": stock,
                "correos": correos, "analitica": analitica, "todo": todo}
    if len(sys.argv) < 2 or sys.argv[1] not in comandos:
        print(__doc__)
        sys.exit(0)
    comandos[sys.argv[1]](*sys.argv[2:])
