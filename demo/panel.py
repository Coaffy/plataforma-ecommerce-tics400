"""Panel web de la demo: http://localhost:8080

Uso (desde la carpeta demo):
    python panel.py

Muestra en vivo los pedidos, el recorrido del coordinador, el stock, la cola,
los correos, la analitica y el costo estimado en AWS, con botones para lanzar cada caso de la demo.
Requiere: pip install boto3
"""
import json
import os
import sys
import time
import urllib.request
import webbrowser
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from boto3.dynamodb.types import TypeDeserializer

import analitica  # consulta en Athena sobre el data lake
import demo  # reutiliza la configuracion y los casos de demo.py

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import costos  # las mismas cifras que COSTOS.md

PUERTO = int(os.environ.get("PANEL_PORT", "8080"))
AQUI = os.path.dirname(os.path.abspath(__file__))
_des = TypeDeserializer()

ddb = demo.cliente("dynamodb")
sqs = demo.cliente("sqs")
s3 = demo.cliente("s3")
sfn = demo.cliente("stepfunctions")


def _plano(v):
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, list):
        return [_plano(x) for x in v]
    if isinstance(v, dict):
        return {k: _plano(x) for k, x in v.items()}
    return v


def _scan(tabla):
    try:
        paginas = ddb.get_paginator("scan").paginate(TableName=tabla)
        return [_plano({k: _des.deserialize(v) for k, v in it.items()}) for p in paginas for it in p.get("Items", [])]
    except Exception:
        return []


def _salud():
    if demo.EN_AWS:
        try:
            demo.cliente("sts").get_caller_identity()
            return True
        except Exception:
            return False
    try:
        with urllib.request.urlopen(f"{demo.ENDPOINT}/_ministack/health", timeout=2) as r:
            return json.loads(r.read()).get("services") is not None
    except Exception:
        return False


def _cola():
    out = {}
    for nombre in ("cola-sync-stock", "cola-sync-stock-dlq"):
        try:
            url = sqs.get_queue_url(QueueName=nombre)["QueueUrl"]
            a = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=[
                "ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"])["Attributes"]
            out[nombre] = {"visibles": int(a.get("ApproximateNumberOfMessages", 0)),
                           "enProceso": int(a.get("ApproximateNumberOfMessagesNotVisible", 0))}
        except Exception:
            out[nombre] = None
    return out


def _lake():
    """Cuantos archivos hay en el data lake (lo que Athena puede consultar)."""
    try:
        pag = s3.get_paginator("list_objects_v2").paginate(Bucket=demo.BUCKET_LAKE, Prefix="pedidos/")
        return sum(p.get("KeyCount", 0) for p in pag)
    except Exception:
        return None


def _correos():
    if demo.EN_AWS:
        return None  # en AWS real SES envia de verdad; no hay buzon que leer
    try:
        with urllib.request.urlopen(f"{demo.ENDPOINT}/_ministack/ses/messages", timeout=2) as r:
            datos = json.loads(r.read()).get("messages", {})
        todos = [m for lista in datos.values() for m in lista]
        todos.sort(key=lambda m: m.get("Timestamp", 0), reverse=True)
        return [{"para": m["To"][0] if m.get("To") else "", "asunto": m.get("Subject", ""),
                 "t": m.get("Timestamp", 0)} for m in todos[:5]]
    except Exception:
        return []


_ultima_analitica = {"total": 0, "pendiente": True}


def accion_analitica():
    """Corre la consulta en Athena (no en la tabla pedidos) y la deja en cache."""
    global _ultima_analitica
    try:
        _ultima_analitica = analitica.consultar(demo.AWS)
    except Exception as e:
        return {"ok": False, "detalle": f"Athena: {e}"}
    c = _ultima_analitica["consulta"]
    return {"ok": True, "detalle": f"Athena: {_ultima_analitica['total']} pedidos en el lake, "
                                   f"{c['ms']} ms, {c['bytesEscaneados']} bytes escaneados, como {c['identidad']}"}


def estado_general():
    pedidos = _scan("pedidos")
    for p in pedidos:
        p.pop("emailCliente", None)
    pedidos.sort(key=lambda p: p.get("creado", ""), reverse=True)
    stock = sorted(_scan("stock"), key=lambda s: s.get("pk", ""))
    return {
        "entorno": "aws" if demo.EN_AWS else "ministack",
        "ministack": _salud(),
        "lake": _lake(),
        "pedidos": pedidos[:25],
        "stock": stock,
        "cola": _cola(),
        "correos": _correos(),
        "analitica": _ultima_analitica,
    }


def recorrido(id_pedido):
    """Pasos del coordinador para un pedido, desde el historial de Step Functions."""
    try:
        cuenta = demo.cliente("sts").get_caller_identity()["Account"]
    except Exception:
        cuenta = "000000000000"
    arn = f"arn:aws:states:{sfn.meta.region_name}:{cuenta}:execution:coordinador-pedido:{id_pedido}"
    try:
        eventos = sfn.get_execution_history(executionArn=arn, maxResults=500)["events"]
    except Exception as e:
        return {"error": str(e), "pasos": []}
    pasos = []
    for ev in eventos:
        tipo = ev["type"]
        t = ev["timestamp"].isoformat() if hasattr(ev["timestamp"], "isoformat") else str(ev["timestamp"])
        if tipo.endswith("StateEntered"):
            pasos.append({"nombre": ev["stateEnteredEventDetails"]["name"], "t": t, "intentos": 0, "errores": [],
                          "resultado": "en curso"})
        elif pasos and tipo == "TaskScheduled":
            pasos[-1]["intentos"] += 1
        elif pasos and tipo in ("TaskFailed", "TaskTimedOut"):
            det = ev.get("taskFailedEventDetails") or ev.get("taskTimedOutEventDetails") or {}
            pasos[-1]["errores"].append(det.get("error", "error"))
        elif pasos and tipo.endswith("StateExited"):
            p = pasos[-1]
            p["resultado"] = "fallo" if p["errores"] and p["intentos"] == len(p["errores"]) else "ok"
    return {"pasos": pasos}


# ---------------------------------------------------------------- acciones

def accion_inventario():
    archivo = os.path.join(AQUI, "datos", "inventario.csv")
    key = f"{demo.TIENDA}/inventario-{int(time.time())}.csv"
    s3.upload_file(archivo, demo.BUCKET, key)
    with open(archivo, encoding="utf-8") as f:
        filas = len(f.read().strip().splitlines()) - 1
    return {"ok": True, "detalle": f"Subido s3://{demo.BUCKET}/{key} ({filas} productos)"}


def accion_pedido(caso):
    if caso not in demo.CASOS:
        return {"ok": False, "detalle": f"caso desconocido: {caso}"}
    items, token = demo.CASOS[caso]
    cuerpo = {"tienda": demo.TIENDA, "claveIdempotencia": f"{caso}-{int(time.time() * 1000)}",
              "cliente": {"email": "cliente@ejemplo.cl"}, "tokenPago": token, "items": items}
    t0 = time.time()
    codigo, resp = demo.api("POST", "/pedidos", cuerpo)
    ms = int((time.time() - t0) * 1000)
    detalle = f"POST /pedidos -> {codigo} en {ms} ms"
    if caso == "duplicado" and codigo == 202:
        codigo2, resp2 = demo.api("POST", "/pedidos", cuerpo)
        detalle += f" | reenvio -> {codigo2}, duplicado={resp2.get('duplicado', False)}"
    return {"ok": codigo == 202, "detalle": detalle, "idPedido": resp.get("idPedido"), "respuesta": resp}


def accion_carga(n):
    """Lanza N pedidos concurrentes en segundo plano; el panel muestra como avanzan."""
    import threading
    threading.Thread(target=demo.lanzar_carga, args=(int(n), 4), daemon=True).start()
    return {"ok": True, "detalle": f"Carga: se repone {demo.SKU_CARGA} y se lanzan {n} pedidos concurrentes"}


def accion_stock(sku, fisico, version):
    codigo, resp = demo.api("PUT", f"/stock/{sku}",
                            {"tienda": demo.TIENDA, "sku": sku, "fisico": int(fisico), "version": int(version)})
    return {"ok": codigo == 202, "detalle": f"PUT /stock/{sku} (fisico {fisico}, version {version}) -> {codigo} {resp}"}


# ---------------------------------------------------------------- servidor

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, datos, codigo=200):
        cuerpo = json.dumps(datos, ensure_ascii=False, default=str).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            with open(os.path.join(AQUI, "panel.html"), "rb") as f:
                cuerpo = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)
        elif self.path == "/api/costos":
            self._json(costos.por_servicio())
        elif self.path == "/api/estado":
            self._json(estado_general())
        elif self.path.startswith("/api/recorrido/"):
            self._json(recorrido(self.path.rsplit("/", 1)[1]))
        else:
            self._json({"error": "no encontrado"}, 404)

    def do_POST(self):
        largo = int(self.headers.get("Content-Length", 0) or 0)
        datos = json.loads(self.rfile.read(largo) or b"{}")
        try:
            if self.path == "/api/inventario":
                self._json(accion_inventario())
            elif self.path == "/api/pedido":
                self._json(accion_pedido(datos.get("caso", "ok")))
            elif self.path == "/api/carga":
                self._json(accion_carga(datos.get("n", 30)))
            elif self.path == "/api/analitica":
                self._json(accion_analitica())
            elif self.path == "/api/stock":
                self._json(accion_stock(datos["sku"], datos["fisico"], datos["version"]))
            else:
                self._json({"error": "no encontrado"}, 404)
        except Exception as e:
            self._json({"ok": False, "detalle": f"Error: {e}"}, 500)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    servidor = ThreadingHTTPServer(("127.0.0.1", PUERTO), Handler)
    url = f"http://localhost:{PUERTO}"
    print(f"Panel de la demo en {url}  (Ctrl+C para detener)")
    if os.environ.get("NO_ABRIR") != "1":
        webbrowser.open(url)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
