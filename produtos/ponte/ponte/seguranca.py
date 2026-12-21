"""Verificações de segurança exigidas pela Shopify (HMAC, session token) e validação de domínios."""
import base64
import hashlib
import hmac
import json
import re
import secrets
import time

LOJA_RE = re.compile(r"^[a-z0-9][a-z0-9\-]{0,60}\.myshopify\.com$")


def loja_valida(shop):
    """Evita SSRF: só aceitamos domínios *.myshopify.com bem formados."""
    return bool(shop) and bool(LOJA_RE.fullmatch(shop))


def hmac_query_valido(params: dict, segredo: str) -> bool:
    """HMAC dos parâmetros de URL (instalação, callback OAuth, abertura do app)."""
    recebido = params.get("hmac", "")
    if not recebido or not segredo:
        return False
    msg = "&".join(f"{k}={v}" for k, v in sorted((k, v) for k, v in params.items() if k not in ("hmac", "signature")))
    esperado = hmac.new(segredo.encode(), msg.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, recebido)


def hmac_webhook_valido(corpo: bytes, cabecalho: str, segredo: str) -> bool:
    if not cabecalho or not segredo:
        return False
    esperado = base64.b64encode(hmac.new(segredo.encode(), corpo, hashlib.sha256).digest()).decode()
    return hmac.compare_digest(esperado, cabecalho)


def _b64url_dec(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def verificar_session_token(token: str, api_key: str, segredo: str, folga=10):
    """Valida o JWT (HS256) que o App Bridge envia. Retorna o domínio da loja ou None."""
    try:
        cab, carga, assin = token.split(".")
        if json.loads(_b64url_dec(cab)).get("alg") != "HS256":
            return None
        esperado = hmac.new(segredo.encode(), f"{cab}.{carga}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(esperado, _b64url_dec(assin)):
            return None
        c = json.loads(_b64url_dec(carga))
        agora = time.time()
        if c.get("exp", 0) < agora - folga or c.get("nbf", 0) > agora + folga:
            return None
        if c.get("aud") != api_key:
            return None
        dest = re.sub(r"^https://", "", c.get("dest", ""))
        iss = re.sub(r"^https://", "", c.get("iss", "")).replace("/admin", "")
        if dest != iss or not loja_valida(dest):
            return None
        return dest
    except Exception:
        return None


def novo_estado():
    return secrets.token_urlsafe(24)


def mascarar_doc(doc):
    d = re.sub(r"\D", "", doc or "")
    return f"***{d[-4:]}" if len(d) >= 4 else "—"
