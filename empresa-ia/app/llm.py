"""Cérebro misto: Claude API para tarefas pesadas, Ollama local para tarefas leves.

Só usa a biblioteca padrão do Python (roda em qualquer Raspberry sem pip).
"""
import json
import os
import re
import time
import urllib.error
import urllib.request


class OrcamentoEsgotado(Exception):
    def __init__(self, tipo):
        super().__init__(f"Orçamento {tipo} esgotado")
        self.tipo = tipo  # "dia" ou "total"


MOCK = os.environ.get("EMPRESA_MOCK") == "1"


def extrair_json(texto):
    """Extrai o primeiro objeto/lista JSON de uma resposta de LLM."""
    m = re.search(r"```(?:json)?\s*(.*?)```", texto, re.S)
    if m:
        texto = m.group(1)
    posicoes = [i for i in (texto.find("{"), texto.find("[")) if i != -1]
    if not posicoes:
        raise ValueError("Nenhum JSON encontrado na resposta")
    obj, _ = json.JSONDecoder().raw_decode(texto[min(posicoes):])
    return obj


class LLM:
    def __init__(self, cfg, mem):
        self.cfg = cfg
        self.mem = mem
        self.api_key = os.environ.get("ANTHROPIC_API_KEY", "")

    # ------------------------------------------------------------------ público
    def chat(self, motor, nivel, system, user, max_tokens=2000, mock=None, web=False):
        """motor: 'claude' ou 'local'; nivel: 'forte' ou 'barato' (só para Claude).
        web=True liga a busca na web da API (o modelo local não pesquisa, então vai para o Claude)."""
        if MOCK:
            time.sleep(0.01)
            return mock if isinstance(mock, str) else json.dumps(mock or {"ok": True}, ensure_ascii=False)

        if web:
            motor = "claude"
        if motor == "local":
            try:
                return self._ollama(system, user, max_tokens)
            except Exception as e:  # Ollama fora do ar -> cai para o Claude barato
                self.mem.log("sistema", "aviso", f"Ollama falhou ({e}); usando Claude barato")
                motor, nivel = "claude", "barato"

        self._checar_orcamento()
        modelo = self.cfg["claude"]["modelo_forte" if nivel == "forte" else "modelo_barato"]
        texto, tin, tout, buscas = self._claude(modelo, system, user, max_tokens, web)
        preco_in, preco_out = self.cfg["claude"]["precos_usd_por_milhao"].get(modelo, [5, 25])
        custo = (tin * preco_in + tout * preco_out) / 1_000_000
        custo += buscas * self.cfg["claude"].get("preco_usd_por_busca", 0.01)
        self.mem.registrar_gasto(custo, tin, tout)
        if buscas:
            self.mem.log("sistema", "busca_web", f"{buscas} buscas na web")
        return texto

    # ------------------------------------------------------------------ interno
    def _checar_orcamento(self):
        o = self.cfg["orcamento"]
        if self.mem.gasto_total() >= o["usd_total"]:
            raise OrcamentoEsgotado("total")
        if self.mem.gasto_hoje() >= o["usd_por_dia"]:
            raise OrcamentoEsgotado("dia")

    def _post(self, url, corpo, headers, timeout):
        req = urllib.request.Request(url, data=json.dumps(corpo).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)

    def _claude(self, modelo, system, user, max_tokens, web=False):
        if not self.api_key:
            raise RuntimeError("Defina ANTHROPIC_API_KEY (veja README)")
        mensagens = [{"role": "user", "content": user}]
        corpo = {"model": modelo, "max_tokens": max_tokens, "system": system, "messages": mensagens}
        if web:
            w = self.cfg["claude"].get("busca_web", {})
            corpo["tools"] = [{"type": w.get("tipo", "web_search_20250305"), "name": "web_search",
                               "max_uses": w.get("max_buscas_por_chamada", 8)}]
        texto, tin, tout, buscas = "", 0, 0, 0
        for _ in range(4):  # a API pode pausar um turno longo de buscas (stop_reason=pause_turn)
            data = self._chamar_claude(corpo)
            uso = data.get("usage", {})
            tin += uso.get("input_tokens", 0)
            tout += uso.get("output_tokens", 0)
            buscas += (uso.get("server_tool_use") or {}).get("web_search_requests", 0)
            texto += "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
            if data.get("stop_reason") != "pause_turn":
                break
            mensagens.append({"role": "assistant", "content": data["content"]})
        return texto, tin, tout, buscas

    def _chamar_claude(self, corpo):
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        espera = 10
        for tentativa in range(6):
            try:
                return self._post("https://api.anthropic.com/v1/messages", corpo, headers, 300)
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503, 529) and tentativa < 5:
                    self.mem.log("sistema", "aviso", f"Claude HTTP {e.code}, nova tentativa em {espera}s")
                    time.sleep(espera)
                    espera = min(espera * 2, 300)
                    continue
                raise RuntimeError(f"Claude HTTP {e.code}: {e.read()[:300]!r}")
            except (urllib.error.URLError, TimeoutError) as e:
                if tentativa < 5:
                    self.mem.log("sistema", "aviso", f"Rede falhou ({e}), nova tentativa em {espera}s")
                    time.sleep(espera)
                    espera = min(espera * 2, 300)
                    continue
                raise

    def _ollama(self, system, user, max_tokens):
        o = self.cfg["ollama"]
        corpo = {
            "model": o["modelo"],
            "stream": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": {"num_predict": max_tokens},
        }
        data = self._post(o["url"].rstrip("/") + "/api/chat", corpo, {"content-type": "application/json"}, 900)
        return data["message"]["content"]
