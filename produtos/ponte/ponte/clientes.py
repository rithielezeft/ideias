"""Clientes HTTP da Shopify (GraphQL Admin) e do Bling (API v3), só com a biblioteca padrão."""
import base64
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import config
from db import agora, daqui
from seguranca import loja_valida


class ErroApi(Exception):
    def __init__(self, msg, status=None, temporario=False):
        super().__init__(msg)
        self.status, self.temporario = status, temporario


def _http(metodo, url, corpo=None, cabecalhos=None, timeout=30):
    dados = None
    cab = dict(cabecalhos or {})
    if corpo is not None:
        if isinstance(corpo, (dict, list)):
            dados = json.dumps(corpo).encode()
            cab.setdefault("Content-Type", "application/json")
        else:
            dados = corpo if isinstance(corpo, bytes) else corpo.encode()
    req = urllib.request.Request(url, data=dados, method=metodo, headers=cab)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            txt = r.read().decode() or "{}"
            return json.loads(txt)
    except urllib.error.HTTPError as e:
        txt = e.read().decode(errors="replace")[:600]
        raise ErroApi(f"HTTP {e.code}: {txt}", e.code, temporario=e.code in (429, 500, 502, 503, 504))
    except (urllib.error.URLError, TimeoutError) as e:
        raise ErroApi(f"Sem conexão: {e}", temporario=True)


# ======================================================================= Shopify
class Shopify:
    def __init__(self, shop, token):
        if not loja_valida(shop):
            raise ValueError("loja inválida")
        self.shop, self.token = shop, token

    def _base(self):
        if config.SHOPIFY_BASE_TESTE:
            return f"{config.SHOPIFY_BASE_TESTE}/{self.shop}"
        return f"https://{self.shop}"

    def gql(self, consulta, variaveis=None):
        r = _http("POST", f"{self._base()}/admin/api/{config.SHOPIFY_API_VERSION}/graphql.json",
                  {"query": consulta, "variables": variaveis or {}},
                  {"X-Shopify-Access-Token": self.token})
        if r.get("errors"):
            msg = json.dumps(r["errors"])[:400]
            raise ErroApi(f"Shopify: {msg}", temporario="THROTTLED" in msg)
        return r["data"]

    @staticmethod
    def trocar_codigo(shop, codigo):
        base = f"{config.SHOPIFY_BASE_TESTE}/{shop}" if config.SHOPIFY_BASE_TESTE else f"https://{shop}"
        r = _http("POST", f"{base}/admin/oauth/access_token",
                  {"client_id": config.SHOPIFY_API_KEY, "client_secret": config.SHOPIFY_API_SECRET, "code": codigo})
        return r["access_token"], r.get("scope", "")

    # --- cobrança (Billing API): a Shopify cobra o lojista e repassa
    def criar_assinatura(self, url_retorno):
        d = self.gql("""mutation($n:String!,$r:URL!,$t:Int!,$teste:Boolean!,$p:Decimal!){
          appSubscriptionCreate(name:$n, returnUrl:$r, trialDays:$t, test:$teste,
            lineItems:[{plan:{appRecurringPricingDetails:{price:{amount:$p,currencyCode:USD},interval:EVERY_30_DAYS}}}]){
            confirmationUrl userErrors{field message}}}""",
                     {"n": config.PLANO_NOME, "r": url_retorno, "t": config.PLANO_TESTE_DIAS,
                      "teste": config.COBRANCA_TESTE, "p": f"{config.PLANO_PRECO_USD:.2f}"})
        res = d["appSubscriptionCreate"]
        if res["userErrors"]:
            raise ErroApi("Shopify cobrança: " + "; ".join(e["message"] for e in res["userErrors"]))
        return res["confirmationUrl"]

    def assinatura_ativa(self):
        d = self.gql("{currentAppInstallation{activeSubscriptions{name status trialDays createdAt}}}")
        subs = d["currentAppInstallation"]["activeSubscriptions"]
        return any(s["status"] == "ACTIVE" for s in subs)

    # --- pedido
    def documento_do_cliente(self, order_gid):
        """CPF/CNPJ coletado no checkout brasileiro (campos localizados)."""
        try:
            d = self.gql("""query($id:ID!){order(id:$id){localizedFields(first:10){nodes{key value}}}}""",
                         {"id": order_gid})
            for n in d["order"]["localizedFields"]["nodes"]:
                if "TAX_CREDENTIAL" in n["key"]:
                    return n["value"]
        except ErroApi:
            pass
        return None

    def gravar_nota(self, order_gid, numero, chave, link):
        campos = [{"ownerId": order_gid, "namespace": "ponte", "key": k, "type": "single_line_text_field", "value": v}
                  for k, v in (("nfe_numero", numero), ("nfe_chave", chave), ("nfe_danfe", link)) if v]
        d = self.gql("""mutation($m:[MetafieldsSetInput!]!){metafieldsSet(metafields:$m){userErrors{message}}}""",
                     {"m": campos})
        erros = d["metafieldsSet"]["userErrors"]
        if erros:
            raise ErroApi("Shopify nota: " + "; ".join(e["message"] for e in erros))
        self.gql("""mutation($id:ID!,$t:[String!]!){tagsAdd(id:$id,tags:$t){userErrors{message}}}""",
                 {"id": order_gid, "t": ["NF-e emitida"]})

    def enviar_rastreio(self, order_gid, codigo, transportadora="Correios"):
        d = self.gql("""query($id:ID!){order(id:$id){fulfillmentOrders(first:10){nodes{id status}}}}""",
                     {"id": order_gid})
        abertos = [n["id"] for n in d["order"]["fulfillmentOrders"]["nodes"]
                   if n["status"] in ("OPEN", "IN_PROGRESS")]
        if not abertos:
            return False  # já enviado ou cancelado
        url = f"https://rastreamento.correios.com.br/app/index.php?objeto={urllib.parse.quote(codigo)}" \
            if transportadora == "Correios" else None
        r = self.gql("""mutation($f:FulfillmentInput!){fulfillmentCreate(fulfillment:$f){
                          fulfillment{id} userErrors{message}}}""",
                     {"f": {"lineItemsByFulfillmentOrder": [{"fulfillmentOrderId": i} for i in abertos],
                            "notifyCustomer": True,
                            "trackingInfo": {"number": codigo, "company": transportadora, "url": url}}})
        erros = r["fulfillmentCreate"]["userErrors"]
        if erros:
            raise ErroApi("Shopify rastreio: " + "; ".join(e["message"] for e in erros))
        return True

    # --- estoque
    def variantes_por_sku(self, skus):
        """Mapa sku -> (inventoryItemId, locationId principal)."""
        loc = self.gql("{locations(first:1, query:\"active:true\"){nodes{id}}}")["locations"]["nodes"]
        if not loc:
            return {}
        local = loc[0]["id"]
        mapa = {}
        for i in range(0, len(skus), 50):
            parte = skus[i:i + 50]
            q = " OR ".join(f"sku:{json.dumps(s)}" for s in parte)
            d = self.gql("""query($q:String!){productVariants(first:100, query:$q){nodes{sku inventoryItem{id}}}}""",
                         {"q": q})
            for n in d["productVariants"]["nodes"]:
                if n["sku"]:
                    mapa[n["sku"]] = (n["inventoryItem"]["id"], local)
        return mapa

    def definir_estoque(self, itens):
        """itens: [(inventoryItemId, locationId, quantidade)]"""
        if not itens:
            return
        r = self.gql("""mutation($i:InventorySetQuantitiesInput!){inventorySetQuantities(input:$i){userErrors{message}}}""",
                     {"i": {"name": "available", "reason": "correction", "ignoreCompareQuantity": True,
                            "quantities": [{"inventoryItemId": a, "locationId": b, "quantity": q} for a, b, q in itens]}})
        erros = r["inventorySetQuantities"]["userErrors"]
        if erros:
            raise ErroApi("Shopify estoque: " + "; ".join(e["message"] for e in erros))


# ======================================================================= Bling
class _Limitador:
    """Garante no máximo N chamadas por segundo por conta Bling."""

    def __init__(self):
        self._ultimo = {}
        self._trava = threading.Lock()

    def esperar(self, chave):
        intervalo = 1.0 / max(config.BLING_REQ_POR_SEG, 0.1)
        with self._trava:
            agora_ = time.monotonic()
            prox = max(self._ultimo.get(chave, 0) + intervalo, agora_)
            self._ultimo[chave] = prox
        time.sleep(max(0, prox - agora_))


LIMITADOR = _Limitador()


class Bling:
    def __init__(self, db, shop):
        self.db, self.shop = db, shop

    @staticmethod
    def _basic():
        return "Basic " + base64.b64encode(f"{config.BLING_CLIENT_ID}:{config.BLING_CLIENT_SECRET}".encode()).decode()

    @classmethod
    def trocar_codigo(cls, codigo):
        r = _http("POST", f"{config.BLING_API}/oauth/token",
                  urllib.parse.urlencode({"grant_type": "authorization_code", "code": codigo}),
                  {"Authorization": cls._basic(), "Content-Type": "application/x-www-form-urlencoded",
                   "Accept": "1.0"})
        return r["access_token"], r["refresh_token"], daqui(int(r.get("expires_in", 21600)) - 120)

    def _token(self):
        l = self.db.one("SELECT bling_access, bling_refresh, bling_expira FROM lojas WHERE shop=?", (self.shop,))
        if not l or not l["bling_refresh"]:
            raise ErroApi("Bling não conectado. Clique em 'Conectar Bling' no app.")
        if l["bling_expira"] and l["bling_expira"] > agora():
            return l["bling_access"]
        try:
            r = _http("POST", f"{config.BLING_API}/oauth/token",
                      urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": l["bling_refresh"]}),
                      {"Authorization": self._basic(), "Content-Type": "application/x-www-form-urlencoded"})
        except ErroApi as e:
            if e.status in (400, 401):
                self.db.run("UPDATE lojas SET bling_access=NULL, bling_refresh=NULL WHERE shop=?", (self.shop,))
                raise ErroApi("A conexão com o Bling expirou. Clique em 'Conectar Bling' de novo.")
            raise
        self.db.run("UPDATE lojas SET bling_access=?, bling_refresh=?, bling_expira=? WHERE shop=?",
                    (r["access_token"], r.get("refresh_token", l["bling_refresh"]),
                     daqui(int(r.get("expires_in", 21600)) - 120), self.shop))
        return r["access_token"]

    def req(self, metodo, caminho, corpo=None, params=None):
        LIMITADOR.esperar(self.shop)
        url = f"{config.BLING_API}{caminho}"
        if params:
            url += "?" + urllib.parse.urlencode(params, doseq=True)
        return _http(metodo, url, corpo, {"Authorization": f"Bearer {self._token()}", "Accept": "application/json"})
