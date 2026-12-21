"""O trabalhador da Ponte: processa a fila com reenvio automático e confere notas, rastreios e estoque.

Tipos de tarefa:
  pedido     pedido pago na Shopify  -> cria contato e pedido no Bling
  cancelar   pedido cancelado na Shopify -> muda a situação no Bling
  conferir   (periódico) pedidos sem nota/rastreio -> busca no Bling e devolve à Shopify
  estoque    (periódico) saldo do Bling -> Shopify, descontando a margem de segurança
"""
import json
import threading
import time
import traceback

import config
import mapeamento as M
from clientes import Bling, ErroApi, Shopify
from db import agora, daqui


def _loja(db, shop):
    return db.one("SELECT * FROM lojas WHERE shop=? AND desinstalada_em IS NULL", (shop,))


def _gid(order_id):
    return f"gid://shopify/Order/{order_id}"


# ---------------------------------------------------------------- tarefas
def tarefa_pedido(db, loja, dados):
    shop, order = loja["shop"], dados
    oid = str(order["id"])
    reg = db.one("SELECT * FROM pedidos WHERE shop=? AND shopify_id=?", (shop, oid))
    if reg and reg["bling_id"]:
        return "já estava no Bling"
    if reg and reg["cancelado"]:
        return "cancelado na Shopify antes do envio (não foi ao Bling)"
    bling, sp = Bling(db, shop), Shopify(shop, loja["shopify_token"])

    # idempotência: se um envio anterior caiu depois de criar no Bling, não duplica
    achados = M.dados(bling.req("GET", "/pedidos/vendas", params={"numerosLojas[]": order.get("name")})) or []
    existente = [p for p in achados if str(p.get("numeroLoja")) == str(order.get("name"))]  # nunca confia só no filtro
    if existente:
        bling_id = str(existente[0]["id"])
    else:
        doc = M.documento(order, sp.documento_do_cliente(_gid(oid)))
        contato_id = None
        if doc:
            achado = M.dados(bling.req("GET", "/contatos", params={"numeroDocumento": doc}))
            if achado:
                contato_id = achado[0]["id"]
        if not contato_id:
            contato_id = M.dados(bling.req("POST", "/contatos", M.contato(order, doc)))["id"]
        bling_id = str(M.dados(bling.req("POST", "/pedidos/vendas", M.pedido(order, contato_id)))["id"])
        if not doc:
            db.registrar(shop, "aviso", f"Pedido {order.get('name')} foi sem CPF/CNPJ. Confira o cliente no Bling "
                                        "antes de emitir a nota.", order.get("name"))
    db.run("""INSERT INTO pedidos(shop, shopify_id, shopify_nome, bling_id, atualizado_em) VALUES (?,?,?,?,?)
              ON CONFLICT(shop, shopify_id) DO UPDATE SET bling_id=excluded.bling_id, atualizado_em=excluded.atualizado_em""",
           (shop, oid, order.get("name"), bling_id, agora()))
    return f"criado no Bling (pedido {bling_id})"


def tarefa_cancelar(db, loja, dados):
    shop, oid = loja["shop"], str(dados["id"])
    reg = db.one("SELECT * FROM pedidos WHERE shop=? AND shopify_id=?", (shop, oid))
    if not reg or not reg["bling_id"]:
        db.run("""INSERT INTO pedidos(shop, shopify_id, shopify_nome, cancelado, atualizado_em) VALUES (?,?,?,1,?)
                  ON CONFLICT(shop, shopify_id) DO UPDATE SET cancelado=1""", (shop, oid, dados.get("name"), agora()))
        db.run("UPDATE fila SET status='feito', ultimo_erro='cancelado antes de ir ao Bling' "
               "WHERE shop=? AND tipo='pedido' AND chave=? AND status!='feito'", (shop, oid))
        return "cancelado antes de chegar ao Bling (nada a fazer)"
    Bling(db, shop).req("PATCH", f"/pedidos/vendas/{reg['bling_id']}/situacoes/{config.SITUACAO_CANCELADO_BLING}")
    db.run("UPDATE pedidos SET cancelado=1, atualizado_em=? WHERE shop=? AND shopify_id=?", (agora(), shop, oid))
    return f"cancelado no Bling (pedido {reg['bling_id']})"


def conferir_pedido(db, loja, reg):
    """Traz nota fiscal e rastreio do Bling para a Shopify. Retorna lista de textos do que fez."""
    shop = loja["shop"]
    bling, sp = Bling(db, shop), Shopify(shop, loja["shopify_token"])
    pb = M.dados(bling.req("GET", f"/pedidos/vendas/{reg['bling_id']}"))
    feito = []
    if not reg["nfe_enviada"]:
        nid = M.id_nota_do_pedido(pb)
        if nid:
            nfe = M.dados(bling.req("GET", f"/nfe/{nid}"))
            if M.nota_autorizada(nfe):
                sp.gravar_nota(_gid(reg["shopify_id"]), str(nfe.get("numero") or ""), nfe.get("chaveAcesso") or "",
                               nfe.get("linkDanfe") or nfe.get("linkPDF") or "")
                db.run("""UPDATE pedidos SET nfe_numero=?, nfe_chave=?, nfe_link=?, nfe_enviada=1, atualizado_em=?
                          WHERE shop=? AND shopify_id=?""",
                       (str(nfe.get("numero") or ""), nfe.get("chaveAcesso"), nfe.get("linkDanfe"), agora(),
                        shop, reg["shopify_id"]))
                feito.append(f"nota {nfe.get('numero')} gravada no pedido {reg['shopify_nome']}")
    if not reg["rastreio_enviado"]:
        cod = M.rastreio_do_pedido(pb)
        if cod:
            enviou = sp.enviar_rastreio(_gid(reg["shopify_id"]), cod)
            db.run("UPDATE pedidos SET rastreio=?, rastreio_enviado=1, atualizado_em=? WHERE shop=? AND shopify_id=?",
                   (cod, agora(), shop, reg["shopify_id"]))
            feito.append(f"rastreio {cod} enviado ao cliente do pedido {reg['shopify_nome']}" if enviou
                         else f"rastreio {cod} registrado (pedido {reg['shopify_nome']} já estava enviado)")
    return feito


def tarefa_conferir(db, loja, _dados):
    pend = db.all("""SELECT * FROM pedidos WHERE shop=? AND bling_id IS NOT NULL AND cancelado=0
                     AND (nfe_enviada=0 OR rastreio_enviado=0) AND atualizado_em > datetime('now','-30 days')
                     ORDER BY atualizado_em LIMIT 40""", (loja["shop"],))
    total = []
    for reg in pend:
        for t in conferir_pedido(db, loja, reg):
            db.registrar(loja["shop"], "ok", t.capitalize(), reg["shopify_nome"])
            total.append(t)
    return f"{len(pend)} pedido(s) conferido(s), {len(total)} atualização(ões)"


def tarefa_estoque(db, loja, _dados):
    if not loja["sincronizar_estoque"]:
        return "sincronia de estoque desligada"
    shop = loja["shop"]
    bling, sp = Bling(db, shop), Shopify(shop, loja["shopify_token"])
    produtos, pagina = [], 1
    while pagina <= 20:
        lote = M.dados(bling.req("GET", "/produtos", params={"pagina": pagina, "limite": 100, "criterio": 2}))
        if not lote:
            break
        produtos += [p for p in lote if p.get("codigo")]
        pagina += 1
    if not produtos:
        return "nenhum produto com código (SKU) no Bling"
    por_id = {str(p["id"]): p["codigo"] for p in produtos}
    saldos = {}
    ids = list(por_id)
    for i in range(0, len(ids), 50):
        for s in M.dados(bling.req("GET", "/estoques/saldos", params={"idsProdutos[]": ids[i:i + 50]})) or []:
            pid = str((s.get("produto") or {}).get("id"))
            if pid in por_id:
                saldos[por_id[pid]] = M.saldo_disponivel(s)
    mapa = sp.variantes_por_sku(list(saldos))
    margem = max(0, int(loja["margem_estoque"] or 0))
    itens = [(mapa[sku][0], mapa[sku][1], max(0, q - margem)) for sku, q in saldos.items() if sku in mapa]
    for i in range(0, len(itens), 100):
        sp.definir_estoque(itens[i:i + 100])
    sem_par = len(saldos) - len(itens)
    return (f"{len(itens)} produto(s) atualizado(s) com margem de {margem}"
            + (f"; {sem_par} SKU(s) do Bling sem par na Shopify" if sem_par else ""))


TAREFAS = {"pedido": tarefa_pedido, "cancelar": tarefa_cancelar, "conferir": tarefa_conferir, "estoque": tarefa_estoque}
NOMES = {"pedido": "Enviar pedido ao Bling", "cancelar": "Cancelar no Bling", "conferir": "Conferir notas e rastreios",
         "estoque": "Atualizar estoque"}


def humanizar(e):
    """Traduz o erro técnico para algo que o lojista entende (o detalhe técnico fica no fim)."""
    msg = str(e)
    if isinstance(e, ErroApi):
        if e.status == 401:
            return "A conexão com o Bling ou a Shopify expirou. Clique em 'Reconectar'."
        if e.status == 429:
            return "O Bling pediu para irmos mais devagar (limite de chamadas)."
        if e.temporario:
            return "O Bling ou a Shopify não respondeu agora (instabilidade)."
        if e.status in (400, 422):
            return f"O Bling recusou os dados. Detalhe: {msg[:300]}"
    return msg[:300]


def limpar_antigos(db):
    db.run("DELETE FROM webhooks_vistos WHERE em < ?", (daqui(-7 * 86400),))
    db.run("DELETE FROM diario WHERE em < ?", (daqui(-90 * 86400),))
    db.run("DELETE FROM fila WHERE status='feito' AND chave!='periodico' AND criado_em < ?", (daqui(-30 * 86400),))
    db.run("DELETE FROM estados_oauth WHERE criado_em < ?", (daqui(-3600),))


def assinatura_ok(db, loja):
    """Cobrança: só trabalha para lojas com assinatura ativa (inclui os dias grátis). Confere a cada 6 h."""
    if loja["assinatura_status"] == "ativa" and (loja["assinatura_conferida_em"] or "") > daqui(-6 * 3600):
        return True
    try:
        ok = Shopify(loja["shop"], loja["shopify_token"]).assinatura_ativa()
    except ErroApi:
        return loja["assinatura_status"] == "ativa"  # na dúvida (rede), mantém o último estado
    db.run("UPDATE lojas SET assinatura_status=?, assinatura_conferida_em=? WHERE shop=?",
           ("ativa" if ok else "inativa", agora(), loja["shop"]))
    return ok


def processar_fila(db, limite=20):
    feitos = 0
    for job in db.proximos(limite):
        loja = _loja(db, job["shop"])
        if not loja:
            db.concluir(job["id"])
            continue
        if not assinatura_ok(db, loja):
            db.run("UPDATE fila SET proxima_em=?, ultimo_erro=? WHERE id=?",
                   (daqui(3600), "Assinatura inativa: ative o plano no app para retomar.", job["id"]))
            continue
        ref = json.loads(job["dados"]).get("name") if job["tipo"] in ("pedido", "cancelar") else None
        try:
            resultado = TAREFAS[job["tipo"]](db, loja, json.loads(job["dados"]))
            db.concluir(job["id"])
            if job["tipo"] in ("pedido", "cancelar"):  # LGPD: não guardamos o pedido inteiro depois de enviado
                db.run("UPDATE fila SET dados=? WHERE id=?", (json.dumps({"name": ref}), job["id"]))
                db.registrar(job["shop"], "ok", f"Pedido {ref}: {resultado}.", ref)
            feitos += 1
        except Exception as e:  # nunca derruba o trabalhador
            msg = humanizar(e) if isinstance(e, (ErroApi, ValueError, KeyError)) else f"Erro inesperado: {e!r}"
            if not isinstance(e, ErroApi):
                traceback.print_exc()
            vai_tentar = db.falhar(job["id"], msg, config.MAX_TENTATIVAS)
            sufixo = "Vamos tentar de novo sozinhos." if vai_tentar else \
                "Paramos de tentar: corrija e clique em 'Tentar de novo'."
            db.registrar(job["shop"], "erro", f"{NOMES[job['tipo']]}{' ' + ref if ref else ''}: {msg} {sufixo}", ref)
    return feitos


def agendar_periodicos(db):
    for l in db.all("SELECT shop FROM lojas WHERE desinstalada_em IS NULL AND bling_refresh IS NOT NULL"):
        db.enfileirar(l["shop"], "conferir", "periodico", {})
        db.enfileirar(l["shop"], "estoque", "periodico", {})


def _reabrir_periodicos(db):
    """Tarefas periódicas concluídas voltam à fila no próximo ciclo."""
    db.run("""UPDATE fila SET status='pendente', tentativas=0,
                proxima_em=CASE tipo WHEN 'conferir' THEN ? ELSE ? END
              WHERE chave='periodico' AND status='feito'""",
           (daqui(config.INTERVALO_CONFERENCIA_SEG), daqui(config.INTERVALO_ESTOQUE_SEG)))


def iniciar_trabalhador(db_fabrica, intervalo=5):
    """Thread de fundo. db_fabrica cria uma conexão própria para a thread."""
    def laco():
        db = db_fabrica()
        while True:
            try:
                agendar_periodicos(db)
                processar_fila(db)
                if time.time() % 3600 < intervalo:
                    limpar_antigos(db)
                _reabrir_periodicos(db)
            except Exception:
                traceback.print_exc()
            time.sleep(intervalo)
    t = threading.Thread(target=laco, daemon=True, name="trabalhador-ponte")
    t.start()
    return t
