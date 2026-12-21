"""Tela do Ponte dentro do admin da Shopify (app embutido com App Bridge).

O visual segue o admin da Shopify, para o lojista se sentir em casa. A identidade fica no nome, no ícone
e nos textos diretos ("o que a ponte fez hoje", "precisa da sua atenção").
"""
import html
import json

import config

CSS = """
:root{--fundo:#f1f1f1;--card:#fff;--tinta:#303030;--suave:#616161;--linha:#e3e3e3;--verde:#0c5132;
--verde-f:#cdfee1;--verm:#8e1f0b;--verm-f:#fedad9;--amar:#4f4700;--amar-f:#fff1b8;--azul:#005bd3}
*{box-sizing:border-box}
body{margin:0;background:var(--fundo);color:var(--tinta);font:14px/1.45 -apple-system,BlinkMacSystemFont,"San Francisco","Segoe UI",Roboto,"Helvetica Neue",sans-serif}
main{max-width:980px;margin:0 auto;padding:20px 16px 48px}
.topo{display:flex;align-items:center;gap:10px;margin-bottom:16px}
.topo h1{font-size:20px;margin:0}
.selo{margin-left:auto;font-weight:600;font-size:12px;padding:3px 10px;border-radius:8px}
.selo.ok{background:var(--verde-f);color:var(--verde)}.selo.atencao{background:var(--amar-f);color:var(--amar)}
.selo.erro{background:var(--verm-f);color:var(--verm)}
.card{background:var(--card);border-radius:12px;box-shadow:0 1px 0 rgba(26,26,26,.07),0 0 0 1px rgba(26,26,26,.05);
padding:16px;margin-bottom:14px}
.card h2{font-size:14px;margin:0 0 10px}
.passos{list-style:none;margin:0;padding:0}
.passos li{display:flex;align-items:center;gap:10px;padding:10px 0;border-top:1px solid var(--linha)}
.passos li:first-child{border-top:0}
.passos .marca{width:22px;height:22px;border-radius:50%;display:grid;place-items:center;font-size:12px;font-weight:700;
border:1.5px dashed #b5b5b5;color:var(--suave);flex:none}
.passos .feito .marca{border:0;background:var(--tinta);color:#fff}
.passos .txt{flex:1}.passos .txt small{display:block;color:var(--suave)}
button,.botao{font:inherit;font-weight:600;border-radius:8px;padding:6px 12px;cursor:pointer;border:0;
background:#303030;color:#fff;box-shadow:0 -1px 0 #000 inset}
button.sec{background:#fff;color:var(--tinta);box-shadow:0 0 0 1px var(--linha) inset,0 -1px 0 #ccc inset}
button:focus-visible{outline:2px solid var(--azul);outline-offset:2px}
button:disabled{opacity:.5;cursor:default}
.numeros{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
.numeros div{padding:4px 0}.numeros b{display:block;font-size:24px;font-weight:650}
.numeros span{color:var(--suave);font-size:13px}
.linha{display:flex;gap:10px;align-items:flex-start;padding:9px 0;border-top:1px solid var(--linha)}
.linha:first-child{border-top:0}
.linha time{color:var(--suave);font-size:12px;white-space:nowrap;padding-top:1px;min-width:92px}
.linha .msg{flex:1}
.ponto{width:8px;height:8px;border-radius:50%;margin-top:6px;flex:none}
.ponto.ok{background:#29845a}.ponto.aviso{background:#c99700}.ponto.erro{background:#e22c38}
.vazio{color:var(--suave);padding:6px 0}
label{display:block;font-weight:600;margin:10px 0 4px}
input[type=number]{font:inherit;width:110px;padding:6px 8px;border:1px solid #8a8a8a;border-radius:8px}
.chk{display:flex;gap:8px;align-items:center;font-weight:400}
.dica{color:var(--suave);font-size:13px;margin:4px 0 0}
.aviso-geral{background:var(--amar-f);color:var(--amar);border-radius:12px;padding:12px 16px;margin-bottom:14px}
@media(max-width:560px){.linha{flex-wrap:wrap}.linha time{min-width:0}}
"""

ICONE = ('<svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true"><rect width="28" height="28" rx="7" '
         'fill="#1f2d3d"/><path d="M4 18h20M7 18v-3a7 7 0 0 1 14 0v3M10 18v-4M14 18v-6M18 18v-4" stroke="#f5c451" '
         'stroke-width="2" fill="none" stroke-linecap="round"/></svg>')

JS = r"""
const $ = s => document.querySelector(s);
const el = (tag, attrs = {}, ...filhos) => { const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) { if (k === 'class') e.className = v; else if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v); }
  for (const f of filhos) e.append(f instanceof Node ? f : document.createTextNode(f ?? '')); return e; };
async function api(caminho, corpo) {
  const token = await shopify.idToken();
  const r = await fetch(caminho, {method: corpo ? 'POST' : 'GET', headers: {'Authorization': 'Bearer ' + token,
    'Content-Type': 'application/json'}, body: corpo ? JSON.stringify(corpo) : undefined});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.erro || 'Falha ' + r.status);
  return d;
}
const hora = iso => { const d = new Date(iso); const hoje = new Date();
  return (d.toDateString() === hoje.toDateString() ? 'hoje ' : d.toLocaleDateString('pt-BR', {day:'2-digit', month:'2-digit'}) + ' ')
    + d.toLocaleTimeString('pt-BR', {hour:'2-digit', minute:'2-digit'}); };

function passo(feito, titulo, detalhe, botao) {
  return el('li', {class: feito ? 'feito' : ''}, el('span', {class: 'marca'}, feito ? '✓' : ''),
    el('span', {class: 'txt'}, titulo, el('small', {}, detalhe)), botao || '');
}

async function conectarBling(ev) {
  ev.target.disabled = true;
  try { const {url} = await api('/api/bling/link', {}); window.open(url, '_blank');
    shopify.toast.show('Autorize no Bling e volte aqui'); setTimeout(carregar, 8000); }
  catch (e) { shopify.toast.show(e.message, {isError: true}); }
  ev.target.disabled = false;
}
async function assinar() { const {url} = await api('/api/assinar', {}); open(url, '_top'); }

function desenhar(d) {
  const sel = $('#selo');
  const problema = !d.bling_conectado || d.assinatura !== 'ativa' || d.erros.length;
  sel.className = 'selo ' + (d.erros.length ? 'erro' : problema ? 'atencao' : 'ok');
  sel.textContent = d.erros.length ? 'Precisa da sua atenção' : problema ? 'Falta configurar' : 'Funcionando';

  const ps = $('#passos'); ps.replaceChildren(
    passo(true, 'Loja Shopify conectada', d.shop),
    passo(d.bling_conectado, 'Conectar o Bling', d.bling_conectado ? 'Conectado. Pedidos pagos vão para o Bling sozinhos.'
      : 'Abre o Bling numa aba nova para você autorizar.', d.bling_conectado ? el('button', {class:'sec', onclick: conectarBling}, 'Reconectar')
      : el('button', {onclick: conectarBling}, 'Conectar Bling')),
    passo(d.assinatura === 'ativa', 'Plano Ponte', d.assinatura === 'ativa' ? 'Ativo (cobrado na sua fatura da Shopify).'
      : `${d.teste_dias} dias grátis, depois US$ ${d.preco} por mês na fatura da Shopify.`,
      d.assinatura === 'ativa' ? '' : el('button', {onclick: assinar}, 'Começar teste grátis')));

  $('#n-pedidos').textContent = d.numeros.pedidos; $('#n-notas').textContent = d.numeros.notas;
  $('#n-rastreios').textContent = d.numeros.rastreios; $('#n-fila').textContent = d.numeros.na_fila;

  const er = $('#erros');
  er.replaceChildren(...(d.erros.length ? d.erros.map(e => el('div', {class: 'linha'}, el('span', {class: 'ponto erro'}),
      el('span', {class: 'msg'}, e.texto), el('button', {class: 'sec', onclick: async ev => { ev.target.disabled = true;
        await api('/api/tentar', {id: e.id}); shopify.toast.show('Vamos tentar de novo agora'); carregar(); }}, 'Tentar de novo')))
    : [el('div', {class: 'vazio'}, 'Nada travado. Quando algo der errado, aparece aqui com o motivo e um botão para tentar de novo.')]));
  $('#card-erros').hidden = false;

  const di = $('#diario');
  di.replaceChildren(...(d.diario.length ? d.diario.map(x => el('div', {class: 'linha'}, el('span', {class: 'ponto ' + x.nivel}),
      el('time', {}, hora(x.em)), el('span', {class: 'msg'}, x.texto)))
    : [el('div', {class: 'vazio'}, 'Ainda nada por aqui. O primeiro pedido pago aparece neste diário.')]));

  $('#margem').value = d.config.margem_estoque; $('#sinc-estoque').checked = !!d.config.sincronizar_estoque;
}

async function carregar() {
  try { desenhar(await api('/api/estado')); }
  catch (e) { $('#selo').textContent = 'Sem conexão com o Ponte'; $('#selo').className = 'selo erro'; }
}
$('#form-config').addEventListener('submit', async ev => { ev.preventDefault();
  try { await api('/api/config', {margem_estoque: +$('#margem').value, sincronizar_estoque: $('#sinc-estoque').checked});
    shopify.toast.show('Configurações salvas'); } catch (e) { shopify.toast.show(e.message, {isError: true}); } });
$('#sincronizar').addEventListener('click', async ev => { ev.target.disabled = true;
  await api('/api/sincronizar', {}); shopify.toast.show('Conferindo notas, rastreios e estoque agora');
  setTimeout(() => { ev.target.disabled = false; carregar(); }, 4000); });
carregar(); setInterval(carregar, 30000);
"""


def app_embutido():
    return f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="shopify-api-key" content="{html.escape(config.SHOPIFY_API_KEY)}">
<script src="https://cdn.shopify.com/shopifycloud/app-bridge.js"></script>
<title>Ponte</title><style>{CSS}</style></head><body><main>
<div class="topo">{ICONE}<h1>Ponte · Shopify ↔ Bling</h1><span id="selo" class="selo atencao">Carregando…</span></div>
<section class="card"><h2>Configuração</h2><ol id="passos" class="passos"></ol></section>
<section class="card"><h2>O que a ponte fez nos últimos 7 dias</h2><div class="numeros">
<div><b id="n-pedidos">–</b><span>pedidos enviados ao Bling</span></div>
<div><b id="n-notas">–</b><span>notas fiscais gravadas na Shopify</span></div>
<div><b id="n-rastreios">–</b><span>rastreios enviados aos clientes</span></div>
<div><b id="n-fila">–</b><span>esperando na fila</span></div></div></section>
<section class="card" id="card-erros" hidden><h2>Precisa da sua atenção</h2><div id="erros"></div></section>
<section class="card"><h2>Diário da ponte</h2><div id="diario"><div class="vazio">Carregando…</div></div></section>
<section class="card"><h2>Ajustes</h2><form id="form-config">
<label for="margem">Margem de segurança do estoque</label>
<input id="margem" type="number" min="0" max="999" step="1" value="1">
<p class="dica">Mostramos na Shopify o saldo do Bling menos essa margem. Evita vender o último item duas vezes.</p>
<label class="chk"><input id="sinc-estoque" type="checkbox"> Atualizar o estoque da Shopify a partir do Bling (a cada 15 min)</label>
<p style="margin-top:14px"><button type="submit">Salvar</button>
<button type="button" class="sec" id="sincronizar">Conferir agora</button></p></form></section>
</main><script>{JS}</script></body></html>"""


def pagina_simples(titulo, texto, ok=True):
    cor = "#0c5132" if ok else "#8e1f0b"
    return f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(titulo)}</title>
<style>{CSS}</style></head><body><main><div class="topo">{ICONE}<h1>Ponte</h1></div>
<section class="card"><h2 style="color:{cor}">{html.escape(titulo)}</h2><p>{html.escape(texto)}</p></section></main></body></html>"""


def redirecionar_topo(url):
    """Sai do iframe do admin com o App Bridge (exigência da Shopify para OAuth e cobrança)."""
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="shopify-api-key" content="{html.escape(config.SHOPIFY_API_KEY)}">
<script src="https://cdn.shopify.com/shopifycloud/app-bridge.js"></script></head>
<body><script>open({json.dumps(url).replace("<", "\\u003c")}, "_top");</script></body></html>"""
