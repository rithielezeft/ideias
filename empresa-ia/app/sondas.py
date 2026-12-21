"""Sondas automáticas da vistoria: checagens objetivas via HTTP (sem LLM, sem custo).

Os inspetores (segurança, SEO, acessibilidade, testador) recebem estes resultados como evidência,
para não depender só da opinião do modelo.
"""
import re
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse


class _Leitor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title, self._no_title = "", False
        self.metas, self.links, self.imgs, self.h1, self.inputs, self.labels_for = [], [], [], 0, [], set()
        self.html_lang, self.scripts_externos, self.forms = None, [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html":
            self.html_lang = a.get("lang")
        elif tag == "title":
            self._no_title = True
        elif tag == "meta":
            self.metas.append(a)
        elif tag == "link":
            self.links.append(a)
        elif tag == "img":
            self.imgs.append(a)
        elif tag == "h1":
            self.h1 += 1
        elif tag in ("input", "select", "textarea") and a.get("type") not in ("hidden", "submit", "button"):
            self.inputs.append(a)
        elif tag == "label" and a.get("for"):
            self.labels_for.add(a["for"])
        elif tag == "script" and a.get("src"):
            self.scripts_externos.append(a["src"])
        elif tag == "form":
            self.forms.append(a)

    def handle_endtag(self, tag):
        if tag == "title":
            self._no_title = False

    def handle_data(self, data):
        if self._no_title:
            self.title += data


def _get(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": "EmpresaIA-Vistoria/1.0"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            corpo = r.read(2_000_000)
            return r.status, dict(r.headers.items()), corpo, time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers.items()), e.read(200_000), time.time() - t0


def _meta(leitor, chave, valor):
    for m in leitor.metas:
        if (m.get(chave) or "").lower() == valor:
            return m.get("content")
    return None


def checar_pagina(base, caminho):
    url = urljoin(base, caminho)
    achados = []

    def falha(area, sev, texto):
        achados.append({"area": area, "severidade": sev, "pagina": caminho, "achado": texto})

    try:
        status, h, corpo, seg = _get(url)
    except Exception as e:
        falha("geral", "alta", f"Página não respondeu: {e}")
        return achados
    hl = {k.lower(): v for k, v in h.items()}
    if status >= 400:
        falha("geral", "alta", f"HTTP {status}")
        return achados
    if seg > 1.5:
        falha("performance", "media", f"Resposta lenta: {seg:.2f}s")
    if len(corpo) > 500_000:
        falha("performance", "media", f"HTML pesado: {len(corpo)//1024} KB")

    # --- segurança (headers)
    for cab, sev in (("content-security-policy", "media"), ("x-content-type-options", "baixa"),
                     ("referrer-policy", "baixa")):
        if cab not in hl:
            falha("seguranca", sev, f"Header ausente: {cab}")
    if "x-frame-options" not in hl and "frame-ancestors" not in hl.get("content-security-policy", ""):
        falha("seguranca", "media", "Sem proteção contra clickjacking (X-Frame-Options / frame-ancestors)")
    if url.startswith("https") and "strict-transport-security" not in hl:
        falha("seguranca", "media", "HTTPS sem HSTS")
    servidor = hl.get("server", "")
    if re.search(r"\d", servidor):
        falha("seguranca", "baixa", f"Header Server expõe versão: {servidor}")
    for ck in [v for k, v in h.items() if k.lower() == "set-cookie"]:
        low = ck.lower()
        if "httponly" not in low:
            falha("seguranca", "alta", f"Cookie sem HttpOnly: {ck.split(';')[0][:30]}")
        if "samesite" not in low:
            falha("seguranca", "media", "Cookie sem SameSite")

    if "html" not in hl.get("content-type", ""):
        return achados
    leitor = _Leitor()
    leitor.feed(corpo.decode("utf-8", "replace"))

    # --- SEO e compatibilidade
    titulo = leitor.title.strip()
    if not titulo:
        falha("seo", "alta", "Sem <title>")
    elif not 15 <= len(titulo) <= 65:
        falha("seo", "baixa", f"<title> com {len(titulo)} caracteres (ideal 15–65)")
    desc = _meta(leitor, "name", "description")
    if not desc:
        falha("seo", "media", "Sem meta description")
    elif not 50 <= len(desc) <= 170:
        falha("seo", "baixa", f"Meta description com {len(desc)} caracteres (ideal 50–170)")
    if not _meta(leitor, "name", "viewport"):
        falha("compatibilidade", "alta", "Sem meta viewport (quebra no celular)")
    if not leitor.html_lang:
        falha("seo", "media", "Sem <html lang>")
    if not any("canonical" in (l.get("rel") or "") for l in leitor.links):
        falha("seo", "baixa", "Sem link canonical")
    if not any("icon" in (l.get("rel") or "") for l in leitor.links):
        falha("compatibilidade", "baixa", "Sem favicon declarado")
    if not _meta(leitor, "property", "og:title"):
        falha("seo", "baixa", "Sem Open Graph (prévia feia ao compartilhar no WhatsApp)")
    if leitor.h1 != 1:
        falha("seo", "baixa", f"{leitor.h1} tags <h1> (ideal: 1)")

    # --- acessibilidade
    sem_alt = [i.get("src") for i in leitor.imgs if "alt" not in i]
    if sem_alt:
        falha("acessibilidade", "media", f"{len(sem_alt)} imagem(ns) sem alt")
    sem_rotulo = [i.get("name") for i in leitor.inputs
                  if i.get("id") not in leitor.labels_for and not i.get("aria-label")]
    if sem_rotulo:
        falha("acessibilidade", "media", f"Campos sem <label for>: {', '.join(map(str, sem_rotulo[:6]))}")
    for s in leitor.scripts_externos:
        if urlparse(s).netloc and urlparse(s).netloc != urlparse(base).netloc:
            falha("seguranca", "baixa", f"Script de terceiro: {s}")
    return achados


def checar_site(base, paginas):
    base = base.rstrip("/") + "/"
    achados = []
    for p in paginas:
        achados += checar_pagina(base, p)
    for arquivo, area in (("robots.txt", "seo"), ("sitemap.xml", "seo")):
        try:
            st, *_ = _get(urljoin(base, arquivo))
            if st != 200:
                achados.append({"area": area, "severidade": "baixa", "pagina": "/" + arquivo, "achado": "Ausente"})
        except Exception:
            pass
    try:  # rota inexistente não deve vazar stack trace
        st, _, corpo, _ = _get(urljoin(base, "nao-existe-xyz"))
        if b"Traceback" in corpo or b"Exception" in corpo:
            achados.append({"area": "seguranca", "severidade": "alta", "pagina": "/nao-existe-xyz",
                            "achado": "Página de erro vaza detalhes internos"})
    except Exception:
        pass
    return achados


def resumo(achados):
    if not achados:
        return "Sondas automáticas: nenhum problema encontrado."
    linhas = [f"- [{a['severidade'].upper()}] {a['area']} {a['pagina']}: {a['achado']}" for a in achados]
    return "Sondas automáticas encontraram:\n" + "\n".join(linhas)
