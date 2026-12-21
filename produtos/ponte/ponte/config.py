"""Configuração do Ponte (tudo por variáveis de ambiente; nada de segredo no código)."""
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent


def _env(nome, padrao=""):
    return os.environ.get(nome, padrao)


# --- Shopify (Partner Dashboard > Apps > Ponte)
SHOPIFY_API_KEY = _env("SHOPIFY_API_KEY")
SHOPIFY_API_SECRET = _env("SHOPIFY_API_SECRET")
SHOPIFY_API_VERSION = _env("SHOPIFY_API_VERSION", "2025-10")
SHOPIFY_ESCOPOS = _env("SHOPIFY_ESCOPOS",
                       "read_orders,write_orders,read_products,read_inventory,write_inventory,"
                       "read_merchant_managed_fulfillment_orders,write_merchant_managed_fulfillment_orders")
# Só para testes: aponta as chamadas da Shopify para um servidor falso (deixe vazio em produção)
SHOPIFY_BASE_TESTE = _env("PONTE_SHOPIFY_BASE_TESTE")

# --- Bling (Central de Extensões > Área do integrador > Ponte)
BLING_CLIENT_ID = _env("BLING_CLIENT_ID")
BLING_CLIENT_SECRET = _env("BLING_CLIENT_SECRET")
BLING_AUTH_URL = _env("BLING_AUTH_URL", "https://www.bling.com.br/Api/v3/oauth/authorize")
BLING_API = _env("BLING_API", "https://api.bling.com.br/Api/v3")
# Limite conservador de chamadas por segundo por conta Bling (confirme no portal developer.bling.com.br)
BLING_REQ_POR_SEG = float(_env("BLING_REQ_POR_SEG", "2"))

# --- App
URL_PUBLICA = _env("PONTE_URL", "http://localhost:8095").rstrip("/")
HOST = _env("PONTE_HOST", "127.0.0.1")
PORTA = int(_env("PONTE_PORTA", "8095"))
DADOS = Path(_env("PONTE_DADOS", str(RAIZ.parent / "dados"))).resolve()

# --- Plano (cobrado pela Shopify, em dólar)
PLANO_NOME = _env("PONTE_PLANO_NOME", "Ponte Essencial")
PLANO_PRECO_USD = float(_env("PONTE_PLANO_PRECO", "9.90"))
PLANO_TESTE_DIAS = int(_env("PONTE_TESTE_DIAS", "14"))
# Cobrança de teste (lojas de desenvolvimento). Em produção deixe "0".
COBRANCA_TESTE = _env("PONTE_COBRANCA_TESTE", "1") == "1"

# --- Sincronia
INTERVALO_CONFERENCIA_SEG = int(_env("PONTE_INTERVALO_CONFERENCIA", "300"))   # notas e rastreios
INTERVALO_ESTOQUE_SEG = int(_env("PONTE_INTERVALO_ESTOQUE", "900"))
MAX_TENTATIVAS = int(_env("PONTE_MAX_TENTATIVAS", "8"))
SITUACAO_CANCELADO_BLING = int(_env("PONTE_SITUACAO_CANCELADO", "12"))  # id da situação "Cancelado" no Bling

SILENCIOSO = _env("PONTE_SILENCIOSO") == "1"


def faltando():
    """Lista o que precisa ser configurado antes de ir para produção."""
    obrig = {"SHOPIFY_API_KEY": SHOPIFY_API_KEY, "SHOPIFY_API_SECRET": SHOPIFY_API_SECRET,
             "BLING_CLIENT_ID": BLING_CLIENT_ID, "BLING_CLIENT_SECRET": BLING_CLIENT_SECRET}
    return [k for k, v in obrig.items() if not v]
