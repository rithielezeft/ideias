"""Tradução entre Shopify e Bling. Toda suposição sobre o formato da API v3 do Bling mora aqui,
para ser ajustada num lugar só depois do primeiro teste com uma conta real.
"""
import re
from decimal import Decimal

SIGLAS_UF = {"AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR",
             "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO"}


def so_digitos(s):
    return re.sub(r"\D", "", s or "")


def documento(order, doc_localizado=None):
    """CPF/CNPJ: campo localizado do checkout > atributo do pedido > empresa no endereço."""
    candidatos = [doc_localizado]
    for a in order.get("note_attributes") or []:
        if re.search(r"cpf|cnpj|documento", str(a.get("name", "")), re.I):
            candidatos.append(a.get("value"))
    for end in (order.get("billing_address"), order.get("shipping_address")):
        if end:
            candidatos.append(end.get("company"))
    for c in candidatos:
        d = so_digitos(c)
        if len(d) in (11, 14):
            return d
    return None


def contato(order, doc):
    end = order.get("shipping_address") or order.get("billing_address") or {}
    cli = order.get("customer") or {}
    nome = (f"{end.get('first_name') or cli.get('first_name') or ''} "
            f"{end.get('last_name') or cli.get('last_name') or ''}").strip() or order.get("email") or "Cliente Shopify"
    uf = (end.get("province_code") or "").upper()
    return {
        "nome": nome[:120],
        "tipo": "J" if doc and len(doc) == 14 else "F",
        "numeroDocumento": doc or "",
        "email": order.get("email") or cli.get("email") or "",
        "celular": so_digitos(end.get("phone") or order.get("phone") or ""),
        "endereco": {"geral": {
            "endereco": (end.get("address1") or "")[:120],
            "numero": _numero(end.get("address1"), end.get("address2")),
            "complemento": (end.get("address2") or "")[:60],
            "bairro": _bairro(end),
            "cep": so_digitos(end.get("zip")),
            "municipio": end.get("city") or "",
            "uf": uf if uf in SIGLAS_UF else "",
        }},
    }


def _numero(a1, a2):
    m = re.search(r",\s*(\d+[A-Za-z]?)\b", a1 or "") or re.search(r"^\s*(\d+[A-Za-z]?)\b", a2 or "")
    return m.group(1) if m else "S/N"


def _bairro(end):
    m = re.search(r"\b(?:bairro|b\.)\s*:?\s*([^,]+)", f"{end.get('address2') or ''}", re.I)
    return (m.group(1).strip() if m else "")[:60]


def pedido(order, contato_id):
    itens = []
    for li in order.get("line_items") or []:
        if not li.get("requires_shipping", True) and Decimal(str(li.get("price") or 0)) == 0:
            continue
        itens.append({
            "codigo": li.get("sku") or str(li.get("variant_id") or li.get("id")),
            "descricao": (li.get("title") or "") + (f" - {li['variant_title']}" if li.get("variant_title") else ""),
            "quantidade": li.get("quantity", 1),
            "valor": float(Decimal(str(li.get("price") or 0))),
            "unidade": "UN",
        })
    frete = sum(Decimal(str(s.get("price") or 0)) for s in order.get("shipping_lines") or [])
    desconto = Decimal(str(order.get("total_discounts") or 0))
    p = {
        "numeroLoja": str(order.get("name") or order.get("order_number") or order["id"]),
        "data": (order.get("processed_at") or order.get("created_at") or "")[:10],
        "contato": {"id": contato_id},
        "itens": itens,
        "transporte": {"frete": float(frete)},
        "observacoes": f"Pedido Shopify {order.get('name', '')} (enviado pelo Ponte)",
    }
    if desconto > 0:
        p["desconto"] = {"valor": float(desconto), "unidade": "REAL"}
    return p


def dados(resposta):
    """A API v3 embrulha quase tudo em {"data": ...}."""
    return (resposta or {}).get("data", resposta)


def id_nota_do_pedido(pedido_bling):
    nf = pedido_bling.get("notaFiscal") or {}
    return str(nf["id"]) if nf.get("id") else None


def rastreio_do_pedido(pedido_bling):
    t = pedido_bling.get("transporte") or {}
    for v in t.get("volumes") or []:
        cod = v.get("codigoRastreamento") or v.get("codigoRastreio")
        if cod:
            return cod.strip()
    return None


def nota_autorizada(nfe):
    """Situações de NF-e autorizada no Bling (confirmar na doc): 5 = Autorizada, 6 = Emitida DANFE."""
    sit = nfe.get("situacao")
    sit = sit.get("id") if isinstance(sit, dict) else sit
    return str(sit) in ("5", "6") and bool(nfe.get("chaveAcesso"))


def saldo_disponivel(item_saldo):
    v = item_saldo.get("saldoVirtualTotal")
    if v is None:
        v = item_saldo.get("saldoFisicoTotal", 0)
    return int(Decimal(str(v or 0)))
