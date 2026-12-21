"""Testes ponta a ponta do Ponte. Rode: python3 -m unittest discover -s tests -v"""
import base64
import hashlib
import hmac
import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import falsos  # noqa: E402

SRV_FALSO, URL_FALSA = falsos.subir()
SEGREDO, CHAVE = "segredo-do-app", "chave-do-app"
os.environ.update(SHOPIFY_API_KEY=CHAVE, SHOPIFY_API_SECRET=SEGREDO, BLING_CLIENT_ID="bling-id",
                  BLING_CLIENT_SECRET="bling-segredo", PONTE_SHOPIFY_BASE_TESTE=URL_FALSA,
                  BLING_API=URL_FALSA + "/bling", BLING_REQ_POR_SEG="1000", PONTE_DADOS=tempfile.mkdtemp(),
                  PONTE_URL="https://ponte.exemplo.com", PONTE_SILENCIOSO="1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ponte"))
import app  # noqa: E402
import mapeamento as M  # noqa: E402
import sincronia  # noqa: E402

SRV = app.ThreadingHTTPServer(("127.0.0.1", 0), app.H)
threading.Thread(target=SRV.serve_forever, daemon=True).start()
LOJA = "loja-teste.myshopify.com"

PEDIDO = {"id": 4501, "name": "#1001", "email": "ana@cliente.com", "created_at": "2026-12-21T10:00:00-03:00",
          "total_discounts": "10.00",
          "customer": {"first_name": "Ana", "last_name": "Souza"},
          "shipping_address": {"first_name": "Ana", "last_name": "Souza", "address1": "Rua das Flores, 120",
                               "address2": "Apto 3, Bairro: Centro", "city": "Campinas", "province_code": "SP",
                               "zip": "13010-000", "phone": "(19) 99999-0000"},
          "line_items": [{"sku": "CAM-P", "title": "Camiseta", "variant_title": "P", "quantity": 2, "price": "59.90"}],
          "shipping_lines": [{"price": "18.50"}]}


def req(metodo, caminho, corpo=None, cab=None):
    c = http.client.HTTPConnection("127.0.0.1", SRV.server_address[1], timeout=10)
    c.request(metodo, caminho, body=corpo, headers=cab or {})
    r = c.getresponse()
    return r.status, r.getheader("Location"), r.read().decode(), r


def assinar_query(params):
    msg = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    return dict(params, hmac=hmac.new(SEGREDO.encode(), msg.encode(), hashlib.sha256).hexdigest())


def jwt(shop=LOJA, aud=CHAVE, segredo=SEGREDO, exp_em=60):
    b = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).rstrip(b"=").decode()  # noqa: E731
    agora = int(time.time())
    cab, carga = b({"alg": "HS256", "typ": "JWT"}), b({"iss": f"https://{shop}/admin", "dest": f"https://{shop}",
                                                     "aud": aud, "sub": "1", "exp": agora + exp_em, "nbf": agora - 5})
    s = base64.urlsafe_b64encode(hmac.new(segredo.encode(), f"{cab}.{carga}".encode(), hashlib.sha256).digest())
    return f"{cab}.{carga}.{s.rstrip(b'=').decode()}"


def api(caminho, corpo=None, token=None):
    cab = {"Authorization": f"Bearer {token or jwt()}", "Content-Type": "application/json"}
    st, _, txt, _ = req("POST" if corpo is not None else "GET", caminho, json.dumps(corpo) if corpo is not None else None, cab)
    return st, json.loads(txt or "{}")


def webhook(topico, dados, wid=None, segredo=SEGREDO, shop=LOJA):
    b = json.dumps(dados).encode()
    h = base64.b64encode(hmac.new(segredo.encode(), b, hashlib.sha256).digest()).decode()
    return req("POST", "/webhooks", b, {"X-Shopify-Hmac-Sha256": h, "X-Shopify-Topic": topico,
                                        "X-Shopify-Shop-Domain": shop, "X-Shopify-Webhook-Id": wid or str(time.time_ns()),
                                        "Content-Type": "application/json"})


def instalar(shop=LOJA):
    st, loc, *_ = req("GET", f"/auth?shop={shop}")
    estado = parse_qs(urlparse(loc).query)["state"][0]
    q = assinar_query({"code": "abc", "shop": shop, "state": estado, "timestamp": str(int(time.time()))})
    return req("GET", "/auth/callback?" + urlencode(q))


def rodar_fila():
    for _ in range(3):
        sincronia.processar_fila(app.db)
    app.db.fechar()


class T1Instalacao(unittest.TestCase):
    def test_1_instala_assina_webhooks_e_cobra(self):
        st, loc, *_ = req("GET", f"/auth?shop={LOJA}")
        self.assertEqual(st, 302)
        self.assertTrue(loc.startswith(f"https://{LOJA}/admin/oauth/authorize?"))
        self.assertIn("redirect_uri=https%3A%2F%2Fponte.exemplo.com%2Fauth%2Fcallback", loc)
        st, loc, *_ = instalar()
        self.assertEqual((st, loc), (302, f"https://{LOJA}/cobranca/ok"))
        topicos = [v["t"] for s, q, v in falsos.E.gql if "webhookSubscriptionCreate" in q]
        self.assertEqual(sorted(topicos), ["APP_UNINSTALLED", "ORDERS_CANCELLED", "ORDERS_PAID"])
        sub = [v for s, q, v in falsos.E.gql if "appSubscriptionCreate" in q][0]
        self.assertEqual((sub["t"], sub["p"]), (14, "9.90"))

    def test_2_callback_adulterado_ou_reusado(self):
        st, loc, *_ = req("GET", f"/auth?shop={LOJA}")
        estado = parse_qs(urlparse(loc).query)["state"][0]
        q = assinar_query({"code": "abc", "shop": LOJA, "state": estado, "timestamp": "1"})
        q["hmac"] = "0" * 64
        self.assertEqual(req("GET", "/auth/callback?" + urlencode(q))[0], 403)
        q = assinar_query({"code": "abc", "shop": "outra.myshopify.com", "state": estado, "timestamp": "1"})
        self.assertEqual(req("GET", "/auth/callback?" + urlencode(q))[0], 403)  # estado era de outra loja/consumido

    def test_3_bloqueia_loja_invalida_ssrf(self):
        for ruim in ("evil.com", "x.myshopify.com.evil.com", "127.0.0.1", "a/b.myshopify.com"):
            self.assertEqual(req("GET", "/auth?" + urlencode({"shop": ruim}))[0], 400, ruim)

    def test_4_abertura_embutida(self):
        q = assinar_query({"shop": LOJA, "host": "abc", "embedded": "1", "timestamp": str(int(time.time()))})
        st, _, corpo, r = req("GET", "/?" + urlencode(q))
        self.assertEqual(st, 200)
        self.assertIn(f'content="{CHAVE}"', corpo)
        self.assertIn(f"frame-ancestors https://{LOJA} https://admin.shopify.com", r.getheader("Content-Security-Policy"))
        q["hmac"] = "f" * 64
        self.assertEqual(req("GET", "/?" + urlencode(q))[0], 400)


class T2Sessao(unittest.TestCase):
    def test_session_token(self):
        self.assertEqual(api("/api/estado")[0], 200)
        for ruim in (jwt(segredo="outro"), jwt(aud="outra-chave"), jwt(exp_em=-120), jwt(shop="nao-instalada.myshopify.com"),
                     "lixo", ""):
            self.assertEqual(api("/api/estado", token=ruim or "x")[0], 401)

    def test_config_valida(self):
        self.assertEqual(api("/api/config", {"margem_estoque": 2, "sincronizar_estoque": True})[0], 200)
        self.assertEqual(api("/api/config", {"margem_estoque": -1})[0], 400)
        self.assertEqual(api("/api/config", {"margem_estoque": "abc"})[0], 400)
        api("/api/config", {"margem_estoque": 1, "sincronizar_estoque": True})


class T3Fluxo(unittest.TestCase):
    def test_1_conecta_bling(self):
        st, d = api("/api/bling/link", {})
        self.assertEqual(st, 200)
        estado = parse_qs(urlparse(d["url"]).query)["state"][0]
        st, _, corpo, _ = req("GET", f"/bling/callback?code=xyz&state={estado}")
        self.assertEqual(st, 200)
        self.assertIn("Bling conectado", corpo)
        self.assertEqual(req("GET", f"/bling/callback?code=xyz&state={estado}")[0], 403)  # não reusa
        self.assertTrue(api("/api/estado")[1]["bling_conectado"])

    def test_2_webhooks_seguros(self):
        self.assertEqual(webhook("orders/paid", PEDIDO, segredo="falso")[0], 401)
        st, *_ = webhook("orders/paid", PEDIDO, wid="w-1")
        self.assertEqual(st, 200)
        st, _, corpo, _ = webhook("orders/paid", PEDIDO, wid="w-1")
        self.assertEqual(corpo, "repetido")

    def test_3_pedido_vai_ao_bling_com_reenvio(self):
        falsos.E.falhar_proximo_pedido = 1                     # Bling fora do ar na primeira tentativa
        sincronia.processar_fila(app.db)
        erros = [x["texto"] for x in app.db.all("SELECT texto FROM diario WHERE nivel='erro'")]
        self.assertTrue(any("Vamos tentar de novo sozinhos" in e for e in erros), erros)
        app.db.run("UPDATE fila SET proxima_em='2000-01-01' WHERE tipo='pedido'")
        rodar_fila()
        p = app.db.one("SELECT * FROM pedidos WHERE shopify_id='4501'")
        self.assertIsNotNone(p["bling_id"])
        self.assertNotEqual(p["bling_id"], "1", "casou com o pedido #999 porque o Bling ignorou o filtro")
        criado = [c for m, cam, c in falsos.E.bling if m == "POST" and cam == "/pedidos/vendas"][-1]
        self.assertEqual(criado["numeroLoja"], "#1001")
        self.assertEqual(criado["itens"][0], {"codigo": "CAM-P", "descricao": "Camiseta - P", "quantidade": 2,
                                              "valor": 59.9, "unidade": "UN"})
        self.assertEqual((criado["transporte"]["frete"], criado["desconto"]["valor"]), (18.5, 10.0))
        contato = falsos.E.contatos[-1]
        self.assertEqual((contato["numeroDocumento"], contato["tipo"]), ("12345678909", "F"))
        self.assertEqual(contato["endereco"]["geral"]["numero"], "120")
        self.assertEqual(contato["endereco"]["geral"]["bairro"], "Centro")
        job = app.db.one("SELECT dados FROM fila WHERE tipo='pedido' AND chave='4501'")
        self.assertNotIn("ana@cliente.com", job["dados"])     # LGPD: pedido completo apagado depois de enviado

    def test_4_nota_e_rastreio_voltam(self):
        falsos.E.nota_emitida, falsos.E.rastreio = True, "QB123456789BR"
        loja = app.db.one("SELECT * FROM lojas WHERE shop=?", (LOJA,))
        self.assertIn("1 pedido(s) conferido(s)", sincronia.tarefa_conferir(app.db, loja, {}))
        meta = [v for s, q, v in falsos.E.gql if "metafieldsSet" in q][-1]["m"]
        self.assertEqual({m["key"]: m["value"] for m in meta}["nfe_numero"], "1234")
        ful = [v for s, q, v in falsos.E.gql if "fulfillmentCreate" in q][-1]["f"]
        self.assertEqual(ful["trackingInfo"]["number"], "QB123456789BR")
        self.assertTrue(ful["notifyCustomer"])
        self.assertIn("0 pedido(s)", sincronia.tarefa_conferir(app.db, loja, {}))  # não manda duas vezes

    def test_5_estoque_com_margem(self):
        loja = app.db.one("SELECT * FROM lojas WHERE shop=?", (LOJA,))
        r = sincronia.tarefa_estoque(app.db, loja, {})
        q = [v for s, qq, v in falsos.E.gql if "inventorySetQuantities" in qq][-1]["i"]["quantities"]
        self.assertEqual({x["inventoryItemId"][-2:]: x["quantity"] for x in q}, {"11": 9, "12": 0})
        self.assertIn("1 SKU(s) do Bling sem par", r)

    def test_6_cancelamento(self):
        webhook("orders/cancelled", {"id": 4501, "name": "#1001"})
        rodar_fila()
        self.assertTrue(any(m == "PATCH" and cam.endswith("/situacoes/12") for m, cam, c in falsos.E.bling))
        webhook("orders/cancelled", {"id": 7777, "name": "#1002"})      # cancelado antes do pago
        webhook("orders/paid", dict(PEDIDO, id=7777, name="#1002"))
        rodar_fila()
        self.assertFalse(any(c and isinstance(c, dict) and c.get("numeroLoja") == "#1002"
                             for m, cam, c in falsos.E.bling if m == "POST"))

    def test_7_tela_mostra_erros_e_permite_tentar(self):
        app.db.run("INSERT INTO fila(shop,tipo,chave,dados,status,proxima_em,ultimo_erro,criado_em) "
                   "VALUES (?,?,?,?,?,?,?,?)", (LOJA, "pedido", "999", json.dumps({"name": "#1003"}), "erro",
                                                "2000", "HTTP 400: produto sem código", "2000"))
        d = api("/api/estado")[1]
        self.assertTrue(any("#1003" in e["texto"] and "produto sem código" in e["texto"] for e in d["erros"]))
        self.assertTrue(api("/api/tentar", {"id": d["erros"][0]["id"]})[1]["ok"])
        self.assertGreaterEqual(d["numeros"]["pedidos"], 1)

    def test_8_assinatura_inativa_pausa(self):
        falsos.E.assinatura = "CANCELLED"
        app.db.run("UPDATE lojas SET assinatura_conferida_em=NULL WHERE shop=?", (LOJA,))
        webhook("orders/paid", dict(PEDIDO, id=8888, name="#1004"))
        rodar_fila()
        j = app.db.one("SELECT * FROM fila WHERE chave='8888'")
        self.assertEqual(j["status"], "pendente")
        self.assertIn("Assinatura inativa", j["ultimo_erro"])
        falsos.E.assinatura = "ACTIVE"
        app.db.run("UPDATE lojas SET assinatura_conferida_em=NULL WHERE shop=?", (LOJA,))


class T4Privacidade(unittest.TestCase):
    def test_desinstalar_e_apagar(self):
        outra = "outra-loja.myshopify.com"
        instalar(outra)
        webhook("app/uninstalled", {}, shop=outra)
        l = app.db.one("SELECT * FROM lojas WHERE shop=?", (outra,))
        self.assertIsNone(l["shopify_token"])
        self.assertEqual(api("/api/estado", token=jwt(shop=outra))[0], 401)
        webhook("shop/redact", {}, shop=outra)
        self.assertIsNone(app.db.one("SELECT * FROM lojas WHERE shop=?", (outra,)))


class TMapeamento(unittest.TestCase):
    def test_documento(self):
        self.assertEqual(M.documento({"note_attributes": [{"name": "CPF/CNPJ", "value": "12.345.678/0001-90"}]}),
                         "12345678000190")
        self.assertEqual(M.documento({"billing_address": {"company": "123.456.789-09"}}), "12345678909")
        self.assertIsNone(M.documento({"billing_address": {"company": "Loja X"}}))
        self.assertEqual(M.documento({}, "111.222.333-44"), "11122233344")

    def test_contato_pj_e_uf_invalida(self):
        c = M.contato({"shipping_address": {"province_code": "XX", "address1": "Av. Brasil 50"}}, "12345678000190")
        self.assertEqual((c["tipo"], c["endereco"]["geral"]["uf"], c["endereco"]["geral"]["numero"]), ("J", "", "S/N"))


if __name__ == "__main__":
    unittest.main()


class TErros(unittest.TestCase):
    def test_humanizar(self):
        from clientes import ErroApi
        self.assertIn("Reconectar", sincronia.humanizar(ErroApi("HTTP 401", 401)))
        self.assertIn("mais devagar", sincronia.humanizar(ErroApi("HTTP 429", 429, True)))
        self.assertIn("instabilidade", sincronia.humanizar(ErroApi("HTTP 503", 503, True)))
        self.assertIn("recusou os dados", sincronia.humanizar(ErroApi("HTTP 400: x", 400)))

    def test_limpeza(self):
        app.db.run("INSERT OR IGNORE INTO webhooks_vistos(id, em) VALUES ('velho', '2000-01-01')")
        sincronia.limpar_antigos(app.db)
        self.assertIsNone(app.db.one("SELECT 1 FROM webhooks_vistos WHERE id='velho'"))
