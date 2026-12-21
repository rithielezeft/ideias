"""Shopify e Bling falsos, para testar o Ponte de ponta a ponta sem internet."""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


class Estado:
    def __init__(self):
        self.gql = []            # (shop, query, variables)
        self.bling = []          # (metodo, caminho, corpo)
        self.falhar_proximo_pedido = 0
        self.assinatura = "ACTIVE"
        self.pedidos = {"1": {"id": 1, "numeroLoja": "#999"}}   # pedido de OUTRA venda já existente
        self.contatos = []
        self.nota_emitida = False
        self.rastreio = None
        self.saldos = {"CAM-P": 10, "CAM-M": 0}


E = Estado()


class Falso(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, codigo=200):
        b = json.dumps(obj).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _corpo(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def do_GET(self):
        self._rotear("GET")

    def do_POST(self):
        self._rotear("POST")

    def do_PATCH(self):
        self._rotear("PATCH")

    def _rotear(self, m):
        u = urlparse(self.path)
        if u.path.startswith("/bling"):
            return self._bling(m, u.path[len("/bling"):], parse_qs(u.query))
        return self._shopify(m, u.path)

    # ------------------------------------------------------------- Shopify
    def _shopify(self, m, caminho):
        shop = caminho.split("/")[1]
        if caminho.endswith("/admin/oauth/access_token"):
            return self._json({"access_token": f"shpat_{shop}", "scope": "read_orders"})
        corpo = json.loads(self._corpo() or b"{}")
        q, v = corpo.get("query", ""), corpo.get("variables", {})
        E.gql.append((shop, q, v))
        if "appSubscriptionCreate" in q:
            return self._json({"data": {"appSubscriptionCreate": {"confirmationUrl": f"https://{shop}/cobranca/ok",
                                                                   "userErrors": []}}})
        if "currentAppInstallation" in q:
            return self._json({"data": {"currentAppInstallation": {"activeSubscriptions": [
                {"name": "Ponte", "status": E.assinatura, "trialDays": 14, "createdAt": "2026-12-21"}]}}})
        if "webhookSubscriptionCreate" in q:
            return self._json({"data": {"webhookSubscriptionCreate": {"userErrors": []}}})
        if "localizedFields" in q:
            return self._json({"data": {"order": {"localizedFields": {"nodes": [
                {"key": "TAX_CREDENTIAL_BR", "value": "123.456.789-09"}]}}}})
        if "metafieldsSet" in q:
            return self._json({"data": {"metafieldsSet": {"userErrors": []}}})
        if "tagsAdd" in q:
            return self._json({"data": {"tagsAdd": {"userErrors": []}}})
        if "fulfillmentOrders" in q:
            return self._json({"data": {"order": {"fulfillmentOrders": {"nodes": [{"id": "gid://shopify/FulfillmentOrder/7",
                                                                                     "status": "OPEN"}]}}}})
        if "fulfillmentCreate" in q:
            return self._json({"data": {"fulfillmentCreate": {"fulfillment": {"id": "f1"}, "userErrors": []}}})
        if "locations" in q:
            return self._json({"data": {"locations": {"nodes": [{"id": "gid://shopify/Location/1"}]}}})
        if "productVariants" in q:
            return self._json({"data": {"productVariants": {"nodes": [
                {"sku": "CAM-P", "inventoryItem": {"id": "gid://shopify/InventoryItem/11"}},
                {"sku": "CAM-M", "inventoryItem": {"id": "gid://shopify/InventoryItem/12"}}]}}})
        if "inventorySetQuantities" in q:
            return self._json({"data": {"inventorySetQuantities": {"userErrors": []}}})
        return self._json({"errors": [{"message": "consulta desconhecida no falso"}]})

    # ------------------------------------------------------------- Bling
    def _bling(self, m, caminho, q):
        corpo = self._corpo()
        dados = json.loads(corpo) if corpo and corpo.startswith(b"{") else corpo.decode()
        E.bling.append((m, caminho, dados))
        if caminho == "/oauth/token":
            return self._json({"access_token": "bling_at", "refresh_token": "bling_rt", "expires_in": 21600})
        if self.headers.get("Authorization") != "Bearer bling_at":
            return self._json({"error": "unauthorized"}, 401)
        if m == "GET" and caminho == "/pedidos/vendas":
            return self._json({"data": list(E.pedidos.values())})  # de propósito IGNORA o filtro numerosLojas
        if m == "POST" and caminho == "/pedidos/vendas":
            if E.falhar_proximo_pedido:
                E.falhar_proximo_pedido -= 1
                return self._json({"error": {"type": "SERVER_ERROR"}}, 503)
            novo = str(len(E.pedidos) + 1)
            E.pedidos[novo] = {"id": int(novo), "numeroLoja": dados["numeroLoja"]}
            return self._json({"data": {"id": int(novo)}}, 201)
        mm = re.fullmatch(r"/pedidos/vendas/(\d+)", caminho)
        if m == "GET" and mm:
            p = {"id": int(mm.group(1)), "numeroLoja": E.pedidos.get(mm.group(1), {}).get("numeroLoja")}
            if E.nota_emitida:
                p["notaFiscal"] = {"id": 555}
            if E.rastreio:
                p["transporte"] = {"volumes": [{"codigoRastreamento": E.rastreio}]}
            return self._json({"data": p})
        if m == "PATCH" and re.fullmatch(r"/pedidos/vendas/\d+/situacoes/\d+", caminho):
            return self._json({}, 204) if False else self._json({})
        if m == "GET" and caminho == "/nfe/555":
            return self._json({"data": {"id": 555, "numero": "1234", "situacao": 5,
                                        "chaveAcesso": "3526" + "1" * 40, "linkDanfe": "https://bling/danfe/555"}})
        if m == "GET" and caminho == "/contatos":
            return self._json({"data": [c for c in E.contatos if c["numeroDocumento"] == q.get("numeroDocumento", [""])[0]]})
        if m == "POST" and caminho == "/contatos":
            c = dict(dados, id=900 + len(E.contatos))
            E.contatos.append(c)
            return self._json({"data": {"id": c["id"]}}, 201)
        if m == "GET" and caminho == "/produtos":
            pag = q.get("pagina", ["1"])[0]
            return self._json({"data": [{"id": 1, "codigo": "CAM-P"}, {"id": 2, "codigo": "CAM-M"},
                                        {"id": 3, "codigo": "SO-NO-BLING"}] if pag == "1" else []})
        if m == "GET" and caminho == "/estoques/saldos":
            ids = q.get("idsProdutos[]", [])
            mapa = {"1": "CAM-P", "2": "CAM-M", "3": "SO-NO-BLING"}
            return self._json({"data": [{"produto": {"id": int(i)}, "saldoVirtualTotal": E.saldos.get(mapa[i], 5)}
                                        for i in ids]})
        return self._json({"error": f"rota falsa desconhecida {m} {caminho}"}, 404)


def subir():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Falso)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"
