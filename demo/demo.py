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
    python demo.py aislamiento           Una API key no puede actuar a nombre de otra tienda
    python demo.py carga 30              30 pedidos concurrentes: cuantos se confirman y por que se rechazan
    python demo.py correos               Correos que envio SES (solo Ministack)
    python demo.py analitica             Consulta analitica en Athena sobre el data lake
    python demo.py todo                  Corre toda la demo en orden, con pausas

Requiere: pip install boto3
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import boto3

import analitica as analitica_athena

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ENDPOINT = os.environ.get("MINISTACK_URL", "http://localhost:4566")
API_URL = os.environ.get("API_URL", f"{ENDPOINT}/_aws/execute-api/ecommerce/demo")
API_KEY = os.environ.get("API_KEY", "clave-tienda-demo-123")
API_KEY_OTRA = os.environ.get("API_KEY_OTRA", "clave-tienda-norte-456")  # key de tienda-norte
BUCKET = os.environ.get("BUCKET_INVENTARIO", "inventario-tiendas")
BUCKET_LAKE = os.environ.get("BUCKET_LAKE", "lake-pedidos")
TIENDA = "tienda-demo"
AQUI = os.path.dirname(os.path.abspath(__file__))

# USAR_AWS_REAL=1: se usan las credenciales de "aws configure" y la region de AWS_DEFAULT_REGION.
# Las variables exactas las imprime: terraform output -raw comando_demo_aws
EN_AWS = os.environ.get("USAR_AWS_REAL") == "1"
AWS = dict(endpoint_url=ENDPOINT, region_name="us-east-1", aws_access_key_id="test", aws_secret_access_key="test")
if EN_AWS:
    AWS = {"region_name": os.environ.get("AWS_DEFAULT_REGION", "us-east-1")}


def cliente(servicio):
    return boto3.client(servicio, **AWS)


def titulo(texto):
    print("\n" + "=" * 70 + f"\n  {texto}\n" + "=" * 70)


def api(metodo, ruta, cuerpo=None, clave=None):
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request(API_URL + ruta, data=datos, method=metodo,
                                 headers={"Content-Type": "application/json", "x-api-key": clave or API_KEY})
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
    if EN_AWS:
        titulo("AWS real")
        ident = cliente("sts").get_caller_identity()
        print(f"  Cuenta {ident['Account']} como {ident['Arn']}")
        codigo, _ = api("GET", "/pedidos/no-existe")
        print(f"  API {API_URL} -> GET de prueba responde {codigo} (404 = la API y la API key funcionan)")
        return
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


ESTADOS_FINALES = ("CONFIRMADO", "RECHAZADO", "REQUIERE_REVISION")
SKU_CARGA = "CALCETIN-100"


def _ms_proceso(p):
    marcas = {h["estado"]: h["t"] for h in p.get("historial", [])}
    fin = marcas.get(p.get("estado"))
    if not fin or "creado" not in p:
        return None
    a = datetime.fromisoformat(p["creado"].replace("Z", "+00:00"))
    b = datetime.fromisoformat(fin.replace("Z", "+00:00"))
    return int((b - a).total_seconds() * 1000)


def _reintentos_throttling(ids):
    """Cuenta los Lambda.TooManyRequestsException en el historial de Step Functions."""
    sfn = cliente("stepfunctions")
    try:
        cuenta = cliente("sts").get_caller_identity()["Account"]
        total = 0
        for i in ids:
            arn = f"arn:aws:states:{sfn.meta.region_name}:{cuenta}:execution:coordinador-pedido:{i}"
            for pag in sfn.get_paginator("get_execution_history").paginate(executionArn=arn):
                for ev in pag["events"]:
                    det = ev.get("taskFailedEventDetails") or {}
                    # AWS: error Lambda.TooManyRequestsException. Ministack: Lambda.Unknown con la causa.
                    if "TooManyRequestsException" in det.get("error", "") + det.get("cause", ""):
                        total += 1
        return total
    except Exception as e:
        print(f"  (no se pudo leer el historial de Step Functions: {e})")
        return None


def lanzar_carga(n, esperar_stock=5):
    """Repone el stock de SKU_CARGA por API y lanza N pedidos concurrentes. Devuelve las respuestas."""
    api("PUT", f"/stock/{SKU_CARGA}",
                    {"tienda": TIENDA, "sku": SKU_CARGA, "fisico": n, "version": int(time.time() * 1000)})
    time.sleep(esperar_stock)
    lote = f"carga{int(time.time())}"

    def lanzar(i):
        cuerpo = {"tienda": TIENDA, "claveIdempotencia": f"{lote}-{i:03d}", "cliente": {"email": "cliente@ejemplo.cl"},
                  "tokenPago": "tok_aprobada", "items": [{"sku": SKU_CARGA, "cantidad": 1, "precio": 4990}]}
        return api("POST", "/pedidos", cuerpo)

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=min(n, 50)) as ex:
        respuestas = list(ex.map(lanzar, range(n)))
    return respuestas, time.time() - t0


def carga(n=30):
    """Lanza N pedidos concurrentes y muestra como responde el sistema ante un peak."""
    n = int(n)
    titulo(f"Carga: {n} pedidos concurrentes de {SKU_CARGA}")
    print(f"  Se repone {SKU_CARGA} a {n} unidades por PUT /stock; cada pedido compra 1.")
    respuestas, segundos = lanzar_carga(n)
    t0 = time.time()
    aceptados = [r["idPedido"] for c, r in respuestas if c == 202]
    codigos = Counter(c for c, _ in respuestas)
    print(f"  {n} POST en {segundos:.1f} s -> {dict(codigos)}")

    print("  Los pedidos que no alcanzan cupo en pago esperan su turno (reintento con backoff y jitter):")
    finales, pendientes, anterior = {}, list(aceptados), None
    limite = time.time() + 420
    while pendientes and time.time() < limite:
        time.sleep(2)
        for i in list(pendientes):
            _, p = api("GET", f"/pedidos/{i}")
            if p.get("estado") in ESTADOS_FINALES:
                finales[i] = p
                pendientes.remove(i)
        conteo = Counter(p["estado"] for p in finales.values())
        linea = "  ".join(f"{e} {conteo.get(e, 0)}" for e in ESTADOS_FINALES) + f"  en proceso {len(pendientes)}"
        if linea != anterior:
            print(f"  t={int(time.time() - t0):>3} s  {linea}")
            anterior = linea

    conteo = Counter(p["estado"] for p in finales.values())
    motivos = Counter(p.get("motivo", "?") for p in finales.values() if p["estado"] != "CONFIRMADO")
    tiempos = sorted(t for t in (_ms_proceso(p) for p in finales.values()) if t is not None)
    print(f"\n  Resultado de {n} pedidos:")
    for e in ESTADOS_FINALES:
        print(f"    {e:<18}{conteo.get(e, 0):>4}")
    if pendientes:
        print(f"    {'sin terminar':<18}{len(pendientes):>4}")
    for m, k in motivos.most_common():
        print(f"      motivo {m}: {k}")
    if tiempos:
        print(f"  Tiempo de proceso: mediana {tiempos[len(tiempos) // 2]} ms, maximo {tiempos[-1]} ms")
    reint = _reintentos_throttling(aceptados)
    if reint is not None:
        print(f"  Reintentos por Lambda.TooManyRequestsException (techo de pago): {reint}")


def aislamiento():
    titulo("Aislamiento entre tiendas: la tienda sale de la API key, no del body")
    cuerpo = {"tienda": "tienda-norte", "claveIdempotencia": f"intruso-{int(time.time())}",
              "cliente": {"email": "cliente@ejemplo.cl"}, "tokenPago": "tok_aprobada",
              "items": [{"sku": "POLERA-001", "cantidad": 1, "precio": 12990}]}
    codigo, resp = api("POST", "/pedidos", cuerpo)
    print(f"  Key de tienda-demo, body dice tienda-norte -> POST /pedidos {codigo}  {resp}")

    cuerpo.update(tienda="tienda-demo", claveIdempotencia=f"propio-{int(time.time())}")
    codigo, resp = api("POST", "/pedidos", cuerpo)
    print(f"  Key de tienda-demo, pedido propio            -> POST /pedidos {codigo}")
    if codigo == 202:
        id_pedido = resp["idPedido"]
        c1, _ = api("GET", f"/pedidos/{id_pedido}")
        c2, r2 = api("GET", f"/pedidos/{id_pedido}", clave=API_KEY_OTRA)
        print(f"  GET /pedidos/{id_pedido} con la key de tienda-demo  -> {c1}")
        print(f"  GET /pedidos/{id_pedido} con la key de tienda-norte -> {c2}  {r2}")

    actual = cliente("dynamodb").get_item(TableName="stock", Key={"pk": {"S": f"{TIENDA}#GORRO-007"}}).get("Item", {})
    version = int(actual.get("versionTienda", {}).get("N", "0")) + 1
    codigo, _ = api("PUT", "/stock/GORRO-007", {"tienda": "tienda-norte", "sku": "OTRO-SKU", "fisico": 7,
                                                 "version": version})
    print(f"\n  PUT /stock/GORRO-007 con key de tienda-demo y body tienda-norte / OTRO-SKU -> {codigo}")
    print("  sync-stock usa la tienda de la key y el sku del path: se actualiza tienda-demo#GORRO-007")
    time.sleep(5)
    mostrar_stock()


def correos():
    if EN_AWS:
        titulo("Correos")
        print("  En AWS real SES los envia de verdad: revisa la bandeja del destinatario.")
        print("  (En modo sandbox, SES solo entrega a direcciones verificadas.)")
        return
    titulo("Correos enviados por SES (Ministack no los envia de verdad: los guarda)")
    with urllib.request.urlopen(f"{ENDPOINT}/_ministack/ses/messages", timeout=5) as r:
        datos = json.loads(r.read())["messages"]
    for mensajes in datos.values():
        for m in mensajes[-10:]:
            print(f"  Para {m['To'][0]:<22} {m['Subject']}")


def analitica():
    titulo("Consulta analitica en Athena (data lake, no la tabla pedidos)")
    print("  pedidos -> DynamoDB Stream -> exportar-eventos -> S3 lake -> Glue -> Athena")
    try:
        a = analitica_athena.consultar(AWS)
    except Exception as e:
        print(f"  No se pudo consultar Athena: {e}")
        return
    c = a["consulta"]
    print(f"  {c['motor']} · como {c['identidad']} · {c['ms']} ms · {c['bytesEscaneados']} bytes escaneados")
    total = a["total"]
    if not total:
        print("  Aun no hay pedidos terminados en el lake.")
        return
    print(f"\n  Pedidos terminados: {total}")
    for estado, n in a["porEstado"].items():
        print(f"    {estado:<18}{n:>4}  ({n * 100 // total}%)")
    print(f"\n  Ingresos confirmados: {pesos(a['ingresos'])}")
    if a["confirmados"]:
        print(f"  Ticket promedio:      {pesos(a['ticket'])}")
    if a["tiempoMs"] is not None:
        print(f"  Tiempo promedio de PENDIENTE a CONFIRMADO: {a['tiempoMs']} ms")
    print("\n  Unidades vendidas por producto:")
    for sku, n in a["unidades"].items():
        print(f"    {sku:<18}{n:>4}")
    if a["motivos"]:
        print("\n  Motivos de rechazo:")
        for m, n in a["motivos"].items():
            print(f"    {m:<24}{n:>4}")
    print("\n  Una de las consultas SQL:")
    for linea in c["sql"].splitlines():
        print("    " + linea.strip())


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
        ("analitica (espera a que el lake reciba los ultimos pedidos)", analitica, []),
    ]
    for nombre, fn, args in pasos:
        input(f"\n[Enter] para: {nombre} ")
        fn(*args)


if __name__ == "__main__":
    comandos = {"salud": salud, "inventario": inventario, "pedido": pedido, "stock": stock,
                "correos": correos, "analitica": analitica, "carga": carga, "aislamiento": aislamiento,
                "todo": todo}
    if len(sys.argv) < 2 or sys.argv[1] not in comandos:
        print(__doc__)
        sys.exit(0)
    comandos[sys.argv[1]](*sys.argv[2:])
