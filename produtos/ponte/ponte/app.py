#!/usr/bin/env python3
"""Ponte: integração Shopify ↔ Bling. Servidor HTTP (só biblioteca padrão), roda numa Raspberry Pi.

  python3 app.py              # sobe o servidor e o trabalhador de sincronia
"""
import json
import sys
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

import config  # noqa: E402
import pagina  # noqa: E402
import seguranca as S  # noqa: E402
import sincronia  # noqa: E402
from clientes import Bling, ErroApi, Shopify  # noqa: E402
from db import DB, agora  # noqa: E402

config.DADOS.mkdir(parents=True, exist_ok=True)
CAMINHO_DB = config.DADOS / "ponte.db"
db = DB(CAMINHO_DB)
try:
    CAMINHO_DB.chmod(0o600)  # tokens das lojas ficam aqui
except OSError:
    pass

TOPICOS = ["ORDERS_PAID", "ORDERS_CANCELLED", "APP_UNINSTALLED"]
ESTADO_VALIDADE_SEG = 600


class Resp(Exception):
    def __init__(self, codigo, corpo=b"", tipo="text/html; charset=utf-8", extra=None):
        self.codigo, self.tipo, self.extra = codigo, tipo, extra or {}
        self.corpo = corpo.encode() if isinstance(corpo, str) else corpo


def json_resp(obj, codigo=200):
    raise Resp(codigo, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")


def ir_para(url):
    raise Resp(302, b"", extra={"Location": url})


class H(BaseHTTPRequestHandler):
    server_version = "Ponte"
    sys_version = ""

    def log_message(self, fmt, *a):
        if not config.SILENCIOSO:
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % a))

    # ------------------------------------------------------------ infraestrutura
    def do_GET(self):
        self._tratar("GET")

    def do_POST(self):
        self._tratar("POST")

    def _tratar(self, metodo):
        u = urllib.parse.urlparse(self.path)
        self.q = dict(urllib.parse.parse_qsl(u.query, keep_blank_values=True))
        self.shop_resp = None
        try:
            rota = ROTAS.get((metodo, u.path))
            if not rota:
                raise Resp(404, pagina.pagina_simples("Página não encontrada", "Confira o endereço.", False))
            rota(self)
        except Resp as r:
            self._enviar(r)
        except Exception:
            traceback.print_exc()
            self._enviar(Resp(500, pagina.pagina_simples("Algo deu errado", "Tente de novo em instantes.", False)))
        finally:
            db.fechar()

    def _enviar(self, r):
        self.send_response(r.codigo)
        self.send_header("Content-Type", r.tipo)
        self.send_header("Content-Length", str(len(r.corpo)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        loja = self.shop_resp if self.shop_resp and S.loja_valida(self.shop_resp) else None
        ancestrais = f"https://{loja} https://admin.shopify.com" if loja else "'none'"
        self.send_header("Content-Security-Policy",
                         f"frame-ancestors {ancestrais}; default-src 'self'; "
                         "script-src 'self' 'unsafe-inline' https://cdn.shopify.com; style-src 'self' 'unsafe-inline'; "
                         "connect-src 'self' https://*.shopify.com; img-src 'self' data: https://cdn.shopify.com")
        if r.tipo.startswith(("text/html", "application/json")):
            self.send_header("Cache-Control", "no-store")
        for k, v in r.extra.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(r.corpo)

    def corpo(self, maximo=2_000_000):
        n = int(self.headers.get("Content-Length") or 0)
        if n > maximo:
            raise Resp(413, "grande demais", "text/plain")
        return self.rfile.read(n) if n else b""

    def loja_da_sessao(self):
        """Toda chamada /api/* exige o session token do App Bridge (JWT assinado pela Shopify)."""
        cab = self.headers.get("Authorization", "")
        shop = S.verificar_session_token(cab[7:], config.SHOPIFY_API_KEY, config.SHOPIFY_API_SECRET) \
            if cab.startswith("Bearer ") else None
        loja = db.one("SELECT * FROM lojas WHERE shop=? AND desinstalada_em IS NULL", (shop,)) if shop else None
        if not loja:
            json_resp({"erro": "Sessão inválida. Recarregue o app."}, 401)
        self.shop_resp = shop
        return loja

    def json_entrada(self):
        try:
            return json.loads(self.corpo(64_000) or b"{}")
        except ValueError:
            json_resp({"erro": "JSON inválido"}, 400)


# ------------------------------------------------------------ instalação e abertura (Shopify)
def rota_inicio(h):
    shop = h.q.get("shop", "")
    if not S.loja_valida(shop) or not S.hmac_query_valido(h.q, config.SHOPIFY_API_SECRET):
        raise Resp(400, pagina.pagina_simples("Abra o Ponte pelo admin da Shopify",
                                              "Este endereço só funciona dentro da sua loja.", False))
    h.shop_resp = shop
    loja = db.one("SELECT * FROM lojas WHERE shop=? AND shopify_token IS NOT NULL AND desinstalada_em IS NULL", (shop,))
    if not loja:
        url = f"{config.URL_PUBLICA}/auth?shop={shop}"
        if h.q.get("embedded") == "1":
            raise Resp(200, pagina.redirecionar_topo(url))
        ir_para(url)
    raise Resp(200, pagina.app_embutido())


def rota_auth(h):
    shop = h.q.get("shop", "")
    if not S.loja_valida(shop):
        raise Resp(400, pagina.pagina_simples("Loja inválida", "Use o endereço sualoja.myshopify.com.", False))
    estado = S.novo_estado()
    db.run("INSERT INTO estados_oauth(estado, shop, tipo, criado_em) VALUES (?,?,?,?)", (estado, shop, "shopify", agora()))
    params = urllib.parse.urlencode({"client_id": config.SHOPIFY_API_KEY, "scope": config.SHOPIFY_ESCOPOS,
                                     "redirect_uri": f"{config.URL_PUBLICA}/auth/callback", "state": estado})
    ir_para(f"https://{shop}/admin/oauth/authorize?{params}")


def _consumir_estado(estado, shop, tipo):
    lim = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - ESTADO_VALIDADE_SEG))
    r = db.one("SELECT * FROM estados_oauth WHERE estado=? AND tipo=?", (estado or "", tipo))
    db.run("DELETE FROM estados_oauth WHERE estado=? OR criado_em<?", (estado or "", lim))
    return bool(r) and r["shop"] == shop and r["criado_em"][:19] >= lim


def rota_auth_callback(h):
    shop = h.q.get("shop", "")
    if not (S.loja_valida(shop) and S.hmac_query_valido(h.q, config.SHOPIFY_API_SECRET)
            and _consumir_estado(h.q.get("state"), shop, "shopify")):
        raise Resp(403, pagina.pagina_simples("Instalação recusada", "Link expirado ou adulterado. Tente instalar de novo.", False))
    token, escopos = Shopify.trocar_codigo(shop, h.q.get("code", ""))
    db.run("""INSERT INTO lojas(shop, shopify_token, escopos, instalada_em) VALUES (?,?,?,?)
              ON CONFLICT(shop) DO UPDATE SET shopify_token=excluded.shopify_token, escopos=excluded.escopos,
              instalada_em=excluded.instalada_em, desinstalada_em=NULL""", (shop, token, escopos, agora()))
    sp = Shopify(shop, token)
    for topico in TOPICOS:
        try:
            sp.gql("""mutation($t:WebhookSubscriptionTopic!,$u:URL!){webhookSubscriptionCreate(topic:$t,
                     webhookSubscription:{callbackUrl:$u, format:JSON}){userErrors{message}}}""",
                   {"t": topico, "u": f"{config.URL_PUBLICA}/webhooks"})
        except ErroApi as e:
            db.registrar(shop, "erro", f"Não consegui assinar o aviso {topico}: {e}")
    db.registrar(shop, "ok", "Ponte instalado na loja. Próximo passo: conectar o Bling.")
    ir_para(sp.criar_assinatura(f"{config.URL_PUBLICA}/cobranca/retorno?shop={shop}"))


def rota_cobranca_retorno(h):
    shop = h.q.get("shop", "")
    loja = db.one("SELECT * FROM lojas WHERE shop=?", (shop,)) if S.loja_valida(shop) else None
    if not loja:
        raise Resp(400, pagina.pagina_simples("Loja não encontrada", "Instale o Ponte de novo.", False))
    db.run("UPDATE lojas SET assinatura_conferida_em=NULL WHERE shop=?", (shop,))  # força conferir na Shopify
    ir_para(f"https://{shop}/admin/apps/{config.SHOPIFY_API_KEY}")


# ------------------------------------------------------------ webhooks (Shopify)
def rota_webhooks(h):
    corpo = h.corpo()
    if not S.hmac_webhook_valido(corpo, h.headers.get("X-Shopify-Hmac-Sha256", ""), config.SHOPIFY_API_SECRET):
        raise Resp(401, "assinatura inválida", "text/plain")
    shop = h.headers.get("X-Shopify-Shop-Domain", "")
    topico = h.headers.get("X-Shopify-Topic", "")
    wid = h.headers.get("X-Shopify-Webhook-Id") or h.headers.get("X-Shopify-Event-Id") or ""
    if not S.loja_valida(shop):
        raise Resp(400, "loja inválida", "text/plain")
    if wid:
        if db.one("SELECT 1 FROM webhooks_vistos WHERE id=?", (wid,)):
            raise Resp(200, "repetido", "text/plain")
        db.run("INSERT INTO webhooks_vistos(id, em) VALUES (?,?)", (wid, agora()))
    dados = json.loads(corpo or b"{}")

    if topico == "orders/paid":
        db.enfileirar(shop, "pedido", dados["id"], dados)
        db.registrar(shop, "ok", f"Pedido {dados.get('name')} pago. Indo para o Bling.", dados.get("name"))
    elif topico == "orders/cancelled":
        db.enfileirar(shop, "cancelar", dados["id"], {"id": dados["id"], "name": dados.get("name")})
    elif topico == "app/uninstalled":
        db.run("""UPDATE lojas SET desinstalada_em=?, shopify_token=NULL, bling_access=NULL, bling_refresh=NULL,
                  assinatura_status='nenhuma' WHERE shop=?""", (agora(), shop))
        db.run("UPDATE fila SET status='feito', dados='{}' WHERE shop=? AND status!='feito'", (shop,))
    elif topico == "customers/redact":  # LGPD/GDPR: apagar dados de um cliente
        ids = [str(i) for i in dados.get("orders_to_redact") or []]
        for oid in ids:
            db.run("DELETE FROM fila WHERE shop=? AND chave=?", (shop, oid))
        db.registrar(shop, "ok", f"Pedido de privacidade atendido: dados de {len(ids)} pedido(s) apagados do Ponte.")
    elif topico == "shop/redact":  # 48 h após desinstalar: apaga tudo da loja
        for t in ("fila", "pedidos", "diario", "lojas"):
            db.run(f"DELETE FROM {t} WHERE shop=?", (shop,))
    elif topico == "customers/data_request":
        db.registrar(shop, "aviso", "A Shopify pediu os dados de um cliente. O Ponte guarda só número do pedido, "
                                    "IDs e nota/rastreio; o pedido completo é apagado depois de enviado ao Bling.")
    raise Resp(200, "ok", "text/plain")


# ------------------------------------------------------------ Bling OAuth
def rota_bling_callback(h):
    r = db.one("SELECT * FROM estados_oauth WHERE estado=? AND tipo='bling'", (h.q.get("state", ""),))
    if not r or not _consumir_estado(h.q.get("state"), r["shop"], "bling"):
        raise Resp(403, pagina.pagina_simples("Link expirado", "Volte ao Ponte na Shopify e clique em 'Conectar Bling'.", False))
    if h.q.get("error") or not h.q.get("code"):
        raise Resp(400, pagina.pagina_simples("Conexão cancelada", "O Bling não foi autorizado. Pode tentar de novo.", False))
    try:
        acesso, refresh, expira = Bling.trocar_codigo(h.q["code"])
    except ErroApi as e:
        db.registrar(r["shop"], "erro", f"Bling recusou a conexão: {e}")
        raise Resp(502, pagina.pagina_simples("O Bling recusou", "Tente de novo em instantes.", False))
    db.run("UPDATE lojas SET bling_access=?, bling_refresh=?, bling_expira=? WHERE shop=?",
           (acesso, refresh, expira, r["shop"]))
    db.registrar(r["shop"], "ok", "Bling conectado. A partir de agora pedidos pagos vão para o Bling sozinhos.")
    db.enfileirar(r["shop"], "conferir", "periodico", {})
    db.enfileirar(r["shop"], "estoque", "periodico", {})
    raise Resp(200, pagina.pagina_simples("Bling conectado!", "Pode fechar esta aba e voltar à Shopify."))


# ------------------------------------------------------------ API da tela (session token)
def api_estado(h):
    loja = h.loja_da_sessao()
    shop = loja["shop"]
    sincronia.assinatura_ok(db, loja)
    loja = db.one("SELECT * FROM lojas WHERE shop=?", (shop,))
    n = lambda sql: db.one(sql, (shop,))[0]  # noqa: E731
    erros = db.all("""SELECT id, tipo, dados, ultimo_erro FROM fila WHERE shop=? AND status='erro'
                      ORDER BY id DESC LIMIT 20""", (shop,))
    json_resp({
        "shop": shop,
        "bling_conectado": bool(loja["bling_refresh"]),
        "assinatura": loja["assinatura_status"],
        "preco": f"{config.PLANO_PRECO_USD:.2f}", "teste_dias": config.PLANO_TESTE_DIAS,
        "numeros": {
            "pedidos": n("SELECT COUNT(*) FROM pedidos WHERE shop=? AND bling_id IS NOT NULL AND atualizado_em>datetime('now','-7 days')"),
            "notas": n("SELECT COUNT(*) FROM pedidos WHERE shop=? AND nfe_enviada=1 AND atualizado_em>datetime('now','-7 days')"),
            "rastreios": n("SELECT COUNT(*) FROM pedidos WHERE shop=? AND rastreio_enviado=1 AND atualizado_em>datetime('now','-7 days')"),
            "na_fila": n("SELECT COUNT(*) FROM fila WHERE shop=? AND status='pendente' AND chave!='periodico'"),
        },
        "erros": [{"id": e["id"], "texto": f"{sincronia.NOMES.get(e['tipo'], e['tipo'])}"
                   f"{' ' + str(json.loads(e['dados']).get('name')) if json.loads(e['dados']).get('name') else ''}: "
                   f"{e['ultimo_erro']}"} for e in erros],
        "diario": [dict(x) for x in db.all("SELECT em, nivel, texto FROM diario WHERE shop=? ORDER BY id DESC LIMIT 40", (shop,))],
        "config": {"margem_estoque": loja["margem_estoque"], "sincronizar_estoque": loja["sincronizar_estoque"]},
    })


def api_config(h):
    loja = h.loja_da_sessao()
    d = h.json_entrada()
    try:
        margem = int(d.get("margem_estoque", 1))
    except (TypeError, ValueError):
        json_resp({"erro": "Margem precisa ser um número inteiro."}, 400)
    if not 0 <= margem <= 999:
        json_resp({"erro": "Margem entre 0 e 999."}, 400)
    db.run("UPDATE lojas SET margem_estoque=?, sincronizar_estoque=? WHERE shop=?",
           (margem, 1 if d.get("sincronizar_estoque") else 0, loja["shop"]))
    json_resp({"ok": True})


def api_tentar(h):
    loja = h.loja_da_sessao()
    try:
        jid = int(h.json_entrada().get("id"))
    except (TypeError, ValueError):
        json_resp({"erro": "id inválido"}, 400)
    json_resp({"ok": bool(db.reabrir(loja["shop"], jid))})


def api_sincronizar(h):
    loja = h.loja_da_sessao()
    db.run("UPDATE fila SET proxima_em=? WHERE shop=? AND chave='periodico'", (agora(), loja["shop"]))
    json_resp({"ok": True})


def api_bling_link(h):
    loja = h.loja_da_sessao()
    if not config.BLING_CLIENT_ID:
        json_resp({"erro": "Ponte sem credenciais do Bling configuradas."}, 503)
    estado = S.novo_estado()
    db.run("INSERT INTO estados_oauth(estado, shop, tipo, criado_em) VALUES (?,?,?,?)",
           (estado, loja["shop"], "bling", agora()))
    url = config.BLING_AUTH_URL + "?" + urllib.parse.urlencode(
        {"response_type": "code", "client_id": config.BLING_CLIENT_ID, "state": estado})
    json_resp({"url": url})


def api_assinar(h):
    loja = h.loja_da_sessao()
    url = Shopify(loja["shop"], loja["shopify_token"]).criar_assinatura(
        f"{config.URL_PUBLICA}/cobranca/retorno?shop={loja['shop']}")
    json_resp({"url": url})


def rota_saude(h):
    db.one("SELECT 1")
    raise Resp(200, "ok", "text/plain")


ROTAS = {
    ("GET", "/"): rota_inicio, ("GET", "/auth"): rota_auth, ("GET", "/auth/callback"): rota_auth_callback,
    ("GET", "/cobranca/retorno"): rota_cobranca_retorno, ("POST", "/webhooks"): rota_webhooks,
    ("GET", "/bling/callback"): rota_bling_callback, ("GET", "/saude"): rota_saude,
    ("GET", "/api/estado"): api_estado, ("POST", "/api/config"): api_config, ("POST", "/api/tentar"): api_tentar,
    ("POST", "/api/sincronizar"): api_sincronizar, ("POST", "/api/bling/link"): api_bling_link,
    ("POST", "/api/assinar"): api_assinar,
}


def main():
    falta = config.faltando()
    if falta:
        print("⚠  Configure antes de usar com lojas reais:", ", ".join(falta))
    sincronia.iniciar_trabalhador(lambda: DB(CAMINHO_DB))
    srv = ThreadingHTTPServer((config.HOST, config.PORTA), H)
    srv.daemon_threads = True
    print(f"Ponte em http://{config.HOST}:{config.PORTA} (público: {config.URL_PUBLICA})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
