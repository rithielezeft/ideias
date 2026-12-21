"""Painel "Diário de Obra": acompanhe ao vivo o que os 20 agentes estão fazendo.

Só leitura. Lê o banco (empresa.db) e as pastas projeto/docs e atas. Sem JavaScript: a página se
atualiza sozinha a cada 15 s.

  python3 app/main.py painel                 # http://127.0.0.1:8090 (só nesta máquina)
  python3 app/main.py painel --rede          # acessível na rede local; exige PAINEL_SENHA
"""
import base64
import hmac
import html
import json
import os
import re
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from agentes import AGENTES, DEPARTAMENTOS

e = html.escape

ETAPAS = [
    ("1_ideacao", "Pesquisa, ideias e tribunal"),
    ("2_produto", "PRD"),
    ("3_arquitetura", "Planta"),
    ("4_design", "Design e júri do artista"),
    ("5_plano_obra", "Plano de obra"),
    ("6_obra", "Obra"),
    ("7_vistoria", "Vistoria e reformas"),
    ("8_lancamento", "Lançamento"),
    ("9_relatorio", "Relatório matinal"),
]

TIPO_ACAO = {"fala": "falou", "arquivo": "entregou arquivo", "reforma": "reformou", "sentenca": "deu sentença",
             "etapa": "", "busca_web": "pesquisou na web", "aviso": "aviso", "orcamento": "orçamento",
             "parada": "parada", "reprovacao_geral": "reprovação geral"}


# ------------------------------------------------------------------ leitura dos dados
class Leitor:
    def __init__(self, base: Path, cfg):
        self.base, self.cfg = base, cfg
        self.docs = base / "projeto" / "docs"
        self.atas = base / "atas"

    def _db(self):
        p = self.base / "empresa.db"
        if not p.exists():
            return None
        c = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5)
        c.row_factory = sqlite3.Row
        return c

    def estado(self, db, chave, padrao=None):
        r = db.execute("SELECT valor FROM estado WHERE chave=?", (chave,)).fetchone()
        return json.loads(r[0]) if r else padrao

    def tudo(self):
        db = self._db()
        if db is None:
            return None
        try:
            d = {
                "fase": self.estado(db, "fase_atual", "-"),
                "etapas": {k: bool(self.estado(db, f"ok:{k}")) for k, _ in ETAPAS},
                "ideia": self.estado(db, "res:1_ideacao"),
                "descartadas": self.estado(db, "ideias_descartadas", []),
                "pendencias": self.estado(db, "pendencias", []),
                "vistoria": self.estado(db, "vistoria_hist", []),
                "ciclo": self.estado(db, "ciclo_pesquisa", 0),
                "eventos": [dict(r) for r in db.execute(
                    "SELECT ts, fase, agente, tipo, substr(conteudo,1,400) conteudo FROM eventos ORDER BY id DESC LIMIT 40")],
                "ultimo": {r["agente"]: dict(r) for r in db.execute(
                    "SELECT agente, ts, tipo, substr(conteudo,1,160) conteudo, MAX(id) FROM eventos GROUP BY agente")},
                "falas": {r["agente"]: r["n"] for r in db.execute(
                    "SELECT agente, COUNT(*) n FROM eventos WHERE tipo IN ('fala','sentenca','busca_web','arquivo','reforma') "
                    "GROUP BY agente")},
                "gasto_hoje": (db.execute("SELECT usd FROM gastos WHERE dia=date('now','localtime')").fetchone() or [0])[0],
                "gasto_total": db.execute("SELECT COALESCE(SUM(usd),0) FROM gastos").fetchone()[0],
            }
            ult = db.execute("SELECT agente FROM eventos WHERE agente!='sistema' ORDER BY id DESC LIMIT 1").fetchone()
            d["agora"] = ult[0] if ult else None
        finally:
            db.close()
        d["atas"] = sorted(p.name for p in self.atas.glob("*.md")) if self.atas.exists() else []
        d["docs"] = sorted(p.name for p in self.docs.iterdir()) if self.docs.exists() else []
        d["parado"] = (self.base / "PARAR").exists()
        return d

    def arquivo_seguro(self, pasta: Path, nome):
        nome = unquote(nome)
        if not re.fullmatch(r"[\w.\-]{1,120}", nome):
            return None
        p = (pasta / nome).resolve()
        return p if p.parent == pasta.resolve() and p.is_file() else None


# ------------------------------------------------------------------ markdown mínimo (seguro)
def md(texto):
    saida, lista = [], False
    for linha in texto.splitlines():
        t = e(linha.rstrip())
        t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
        t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
        t = re.sub(r"(https?://[^\s<]+)", r'<a href="\1" rel="noopener noreferrer" target="_blank">\1</a>', t)
        if re.match(r"^\s*[-*] ", t) or re.match(r"^\s*\d+\. ", t):
            if not lista:
                saida.append("<ul>")
                lista = True
            saida.append("<li>" + re.sub(r"^\s*([-*]|\d+\.) ", "", t) + "</li>")
            continue
        if lista:
            saida.append("</ul>")
            lista = False
        m = re.match(r"^(#{1,4}) (.*)", t)
        if m:
            n = min(len(m.group(1)) + 1, 4)
            saida.append(f"<h{n}>{m.group(2)}</h{n}>")
        elif t.startswith("|"):
            cel = [c.strip() for c in t.strip("|").split("|")]
            if not all(re.fullmatch(r":?-+:?", c) for c in cel):
                saida.append("<div class='md-linha'>" + "".join(f"<span>{c}</span>" for c in cel) + "</div>")
        elif t.strip() == "---":
            saida.append("<hr>")
        elif t.strip():
            saida.append(f"<p>{t}</p>")
    if lista:
        saida.append("</ul>")
    return "\n".join(saida)


# ------------------------------------------------------------------ HTML
CSS = """
:root{--papel:#f3eee2;--folha:#fbf8f1;--tinta:#1f1b16;--lapis:#6b645a;--linha:#d9d1bf;--carimbo:#a8261d;
--verde:#2c6a3c;--azul:#1f4e79;--mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace;
--serif:"Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif}
*{box-sizing:border-box}html{background:var(--papel)}
body{margin:0;color:var(--tinta);font:15px/1.55 var(--serif);background:var(--papel)}
a{color:var(--azul)}
.cab{border-bottom:3px double var(--tinta);padding:18px 22px 12px;display:flex;flex-wrap:wrap;gap:6px 24px;align-items:baseline}
.cab h1{font-size:30px;margin:0;letter-spacing:.5px;font-variant:small-caps}
.cab .meta{font:12px var(--mono);color:var(--lapis)}
.cab .fase{margin-left:auto;font:13px var(--mono);border:1.5px solid var(--tinta);padding:3px 10px}
main{padding:18px 22px 50px;display:grid;gap:22px;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));align-items:start}
section{background:var(--folha);border:1px solid var(--linha);padding:14px 16px 16px;
 background-image:repeating-linear-gradient(transparent 0 27px,#ece5d4 27px 28px)}
section.larga{grid-column:1/-1}
h2{font-size:13px;font-family:var(--mono);text-transform:uppercase;letter-spacing:2px;margin:0 0 10px;
 padding-bottom:6px;border-bottom:1px solid var(--tinta)}
h3{font-size:17px;margin:14px 0 4px}
.etapas{list-style:none;margin:0;padding:0;counter-reset:e}
.etapas li{display:flex;gap:10px;align-items:baseline;padding:3px 0;border-bottom:1px dotted var(--linha)}
.etapas li:before{counter-increment:e;content:counter(e,decimal-leading-zero);font:12px var(--mono);color:var(--lapis)}
.etapas .st{margin-left:auto;font:12px var(--mono)}
.ok{color:var(--verde)}.agora{color:var(--carimbo);font-weight:700}
.dept{margin-bottom:10px}.dept b{font:12px var(--mono);letter-spacing:1px;text-transform:uppercase;color:var(--lapis)}
.ag{display:grid;grid-template-columns:1fr auto;gap:0 8px;padding:4px 0;border-bottom:1px dotted var(--linha)}
.ag .nome{font-weight:700}.ag .cargo{color:var(--lapis);font-size:13px}
.ag .acao{grid-column:1/-1;font:12px var(--mono);color:var(--lapis);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ag.falando .nome:after{content:" ◂ trabalhando agora";font:11px var(--mono);color:var(--carimbo)}
.n{font:12px var(--mono);color:var(--lapis)}
.carimbo{display:inline-block;border:2.5px solid currentColor;padding:2px 10px;font:700 13px var(--mono);
 letter-spacing:2px;transform:rotate(-3deg);text-transform:uppercase}
.carimbo.sim{color:var(--verde)}.carimbo.nao{color:var(--carimbo)}
.ideia{font-size:19px;margin:6px 0}
.placar{list-style:none;padding:0;margin:0}.placar li{padding:5px 0;border-bottom:1px dotted var(--linha);font-size:14px}
.placar li:before{content:"✗ ";color:var(--carimbo);font-family:var(--mono)}
.diario{font:12.5px/1.5 var(--mono);max-height:520px;overflow:auto}
.diario div{padding:3px 0;border-bottom:1px dotted var(--linha)}
.diario time{color:var(--lapis)}.diario .quem{font-weight:700}
.num{font:700 28px var(--mono)}.lbl{font-size:13px;color:var(--lapis)}
.dois{display:flex;gap:28px}
.lista a{display:block;padding:3px 0;font:13px var(--mono)}
.notas span{display:inline-block;margin:2px 10px 2px 0;font:12px var(--mono)}
.aviso{border:2px solid var(--carimbo);color:var(--carimbo);padding:8px 12px;font:13px var(--mono)}
.doc{max-width:860px;margin:0 auto;padding:20px 22px 60px}
.doc section{background-image:none}
.doc pre{white-space:pre-wrap;font:13px/1.5 var(--mono);background:#efe8d8;padding:12px;overflow:auto}
.md-linha{display:flex;gap:10px;border-bottom:1px dotted var(--linha);padding:3px 0;font-size:14px}
.md-linha span{flex:1}
code{font-family:var(--mono);font-size:.9em;background:#ece4d2;padding:0 3px}
@media(max-width:600px){.cab h1{font-size:24px}.cab .fase{margin-left:0}main{padding:12px}}
"""


def pagina(titulo, corpo, refresh=True):
    meta = '<meta http-equiv="refresh" content="15">' if refresh else ""
    return f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">{meta}
<title>{e(titulo)}</title><style>{CSS}</style></head><body>{corpo}</body></html>"""


def render_inicio(d, cfg, rotulo=""):
    if d is None:
        return pagina("Diário de Obra", "<div class='doc'><h1>Diário de Obra</h1><p>A empresa ainda não começou. "
                      "Rode <code>python3 app/main.py rodar</code>.</p></div>")
    fase_atual = d["fase"]
    # etapas
    lis = []
    for k, nome in ETAPAS:
        if d["etapas"].get(k):
            st = "<span class='st ok'>✓ concluída</span>"
        elif fase_atual == k:
            st = "<span class='st agora'>● em andamento</span>"
        else:
            st = "<span class='st n'>—</span>"
        lis.append(f"<li><span>{e(nome)}</span>{st}</li>")
    etapas = f"<ol class='etapas'>{''.join(lis)}</ol>"

    # quadro de pessoal
    quadro = []
    for dep, chaves in DEPARTAMENTOS.items():
        linhas = []
        for k in chaves:
            nome, cargo = AGENTES[k][0], AGENTES[k][1]
            u = d["ultimo"].get(k)
            acao = (f"{u['ts'][11:16]} · {TIPO_ACAO.get(u['tipo'], u['tipo'])}: {u['conteudo']}" if u
                    else "aguardando a vez")
            falas = d["falas"].get(k, 0)
            ativa = fase_atual in dict(ETAPAS) and not d["etapas"].get(fase_atual) and not d["parado"]
            cls = "ag falando" if ativa and d.get("agora") == k else "ag"
            linhas.append(f"<div class='{cls}'><span><span class='nome'>{e(nome)}</span> "
                          f"<span class='cargo'>{e(cargo)}</span></span><span class='n'>{falas} {'ação' if falas == 1 else 'ações'}</span>"
                          f"<span class='acao'>{e(acao)}</span></div>")
        quadro.append(f"<div class='dept'><b>{e(dep)}</b>{''.join(linhas)}</div>")

    # ideia
    ideia = d.get("ideia")
    if ideia:
        s = ideia.get("sentenca", {})
        dor = ideia.get("dor", {})
        veredito = {"APROVADO": "aprovado", "APROVADO_COM_CONDICOES": "aprovado com condições"}.get(
            s.get("veredito"), str(s.get("veredito", "aprovada")).replace("_", " "))
        bloco_ideia = (f"<span class='carimbo sim'>{e(veredito)}"
                       f" · {e(str(s.get('nota', '')))}</span>"
                       f"<p class='ideia'><b>{e(ideia.get('nome', ''))}</b></p>"
                       f"<p>{e(ideia.get('solucao', '') or ideia.get('problema', ''))}</p>"
                       + (f"<p class='n'>Dor {e(dor.get('id', ''))}: {e(dor.get('dor', ''))} · "
                          f"{len(dor.get('evidencias', []))} fontes</p>" if dor else "")
                       + ("<h3>Condições do tribunal</h3><ul>" + "".join(f"<li>{e(c)}</li>" for c in s.get("condicoes", []))
                          + "</ul>" if s.get("condicoes") else ""))
    elif d["descartadas"]:
        bloco_ideia = (f"<span class='carimbo nao'>nenhuma aprovada ainda</span><p class='n'>Ciclo de pesquisa {d['ciclo']}</p>")
    else:
        bloco_ideia = "<p class='n'>O pesquisador ainda está em campo.</p>"
    placar = "".join(f"<li>{e(x)}</li>" for x in d["descartadas"]) or "<li>nenhuma ainda</li>"

    # vistoria
    vist = ""
    for v in d["vistoria"]:
        notas = "".join(f"<span>{e(AGENTES[k][0])} {n:g}</span>" for k, n in v.get("notas", {}).items() if k in AGENTES)
        vist += (f"<h3>Rodada {v['rodada']}</h3><div class='notas'>{notas}</div>"
                 f"<p class='n'>{v['altas']} pedido(s) alto(s) · {v['medias']} médio(s)</p>")
    vist = vist or "<p class='n'>A vistoria começa depois da obra.</p>"
    pend = "".join(f"<li>{e(p.get('arquivo', '-'))}: {e('; '.join(p.get('problemas', []))[:200])}</li>"
                   for p in d["pendencias"])

    # diário
    diario = "".join(
        f"<div><time>{e(x['ts'][5:16].replace('T', ' '))}</time> <span class='quem'>"
        f"{e(AGENTES[x['agente']][0] if x['agente'] in AGENTES else x['agente'])}</span> "
        f"<span class='n'>[{e(x['fase'] or '')}]</span> {e(TIPO_ACAO.get(x['tipo'], x['tipo']))} "
        f"{e(x['conteudo'][:220])}</div>" for x in d["eventos"])

    o = cfg.get("orcamento", {})
    atas = "".join(f"<a href='ata/{e(a)}'>{e(a)}</a>" for a in d["atas"]) or "<span class='n'>nenhuma</span>"
    docs = "".join(f"<a href='doc/{e(a)}'>{e(a)}</a>" for a in d["docs"]) or "<span class='n'>nenhum</span>"
    aviso = "<p class='aviso'>⏸ Parada solicitada pelos donos.</p>" if d["parado"] else ""
    corpo = f"""
<header class="cab"><h1>Diário de Obra</h1>
<span class="meta">Empresa IA · 20 agentes · {e(rotulo) or 'atualiza a cada 15 s'}</span>
<span class="fase">fase: {e(str(fase_atual))}</span></header>
<main>
<section>{aviso}<h2>Linha de produção</h2>{etapas}</section>
<section><h2>Ideia em construção</h2>{bloco_ideia}</section>
<section><h2>Caixa</h2><div class="dois"><div><div class="num">US$ {d['gasto_hoje']:.2f}</div>
<div class="lbl">hoje · teto US$ {float(o.get('usd_por_dia', 0)):.2f}</div></div><div><div class="num">US$ {d['gasto_total']:.2f}</div>
<div class="lbl">total · teto US$ {float(o.get('usd_total', 0)):.2f}</div></div></div></section>
<section class="larga"><h2>Quadro de pessoal</h2>
<div style="display:grid;gap:4px 28px;grid-template-columns:repeat(auto-fit,minmax(280px,1fr))">{''.join(quadro)}</div></section>
<section><h2>Ideias reprovadas</h2><ul class="placar">{placar}</ul></section>
<section><h2>Vistoria</h2>{vist}{('<h3>Pendências</h3><ul>' + pend + '</ul>') if pend else ''}</section>
<section><h2>Atas do tribunal</h2><div class="lista">{atas}</div><h2 style="margin-top:16px">Documentos</h2>
<div class="lista">{docs}</div></section>
<section class="larga"><h2>Diário (últimos 40 registros)</h2><div class="diario">{diario or 'vazio'}</div></section>
</main>"""
    return pagina("Diário de Obra · Empresa IA", corpo)


def render_doc(nome, texto):
    if nome.endswith(".md"):
        corpo = md(texto)
    else:
        try:
            texto = json.dumps(json.loads(texto), ensure_ascii=False, indent=2)
        except ValueError:
            pass
        corpo = f"<pre>{e(texto)}</pre>"
    return pagina(nome, f"<div class='doc'><p><a href='../'>← voltar ao diário</a></p>"
                        f"<section><h2>{e(nome)}</h2>{corpo}</section></div>", refresh=False)


# ------------------------------------------------------------------ servidor
def criar_handler(leitor, cfg, senha):
    class H(BaseHTTPRequestHandler):
        server_version = "Painel"
        sys_version = ""

        def log_message(self, *a):
            pass

        def _enviar(self, cod, corpo, tipo="text/html; charset=utf-8", extra=None):
            dados = corpo.encode()
            self.send_response(cod)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(dados)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'none'")
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(dados)

        def _autorizado(self):
            if not senha:
                return True
            cab = self.headers.get("Authorization", "")
            if cab.startswith("Basic "):
                try:
                    _, _, s = base64.b64decode(cab[6:]).decode().partition(":")
                    return hmac.compare_digest(s, senha)
                except Exception:
                    return False
            return False

        def do_GET(self):
            if not self._autorizado():
                return self._enviar(401, "Senha necessária", "text/plain",
                                    {"WWW-Authenticate": 'Basic realm="Diario de Obra"'})
            caminho = self.path.split("?")[0]
            if caminho == "/":
                return self._enviar(200, render_inicio(leitor.tudo(), cfg))
            for prefixo, pasta in (("/ata/", leitor.atas), ("/doc/", leitor.docs)):
                if caminho.startswith(prefixo):
                    p = leitor.arquivo_seguro(pasta, caminho[len(prefixo):])
                    if not p:
                        break
                    return self._enviar(200, render_doc(p.name, p.read_text(encoding="utf-8", errors="replace")[:400_000]))
            self._enviar(404, pagina("404", "<div class='doc'><p>Não encontrado. <a href='/'>voltar</a></p></div>", False))

    return H


def servir(cfg, base, rede=False, porta=8090):
    senha = os.environ.get("PAINEL_SENHA", "")
    if rede and len(senha) < 8:
        raise SystemExit("Para abrir na rede, defina PAINEL_SENHA com 8+ caracteres.")
    host = "0.0.0.0" if rede else "127.0.0.1"
    srv = ThreadingHTTPServer((host, porta), criar_handler(Leitor(base, cfg), cfg, senha))
    print(f"Diário de Obra em http://{'IP-DA-PI' if rede else '127.0.0.1'}:{porta}  (Ctrl+C para sair)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
