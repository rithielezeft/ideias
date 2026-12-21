"""Pipeline da empresa: ideação -> produto -> arquitetura -> design -> obra -> vistoria -> lançamento -> relatório.

Cada etapa é salva no SQLite. Se a Pi reiniciar, a empresa continua de onde parou.
"""
import json
import re
from pathlib import Path

from agentes import contratar_todos
from llm import LLM
from memoria import Memoria, agora
from tribunal import Tribunal
import sondas
import vistoria_app


class ParadaSolicitada(Exception):
    pass


class IdeiaReprovada(Exception):
    pass


ANGULOS_PADRAO = [
    "trabalho manual repetitivo em pequenos negócios de serviço (oficinas, clínicas veterinárias, escritórios contábeis, escolas)",
    "reclamações de profissionais autônomos sobre ferramentas que usam hoje (avaliações ruins de apps)",
    "obrigações novas criadas por leis ou regras de 2025-2026 que pequenas empresas não sabem cumprir",
]

FORMATO_DORES = """{"dores": [{"id": "D1", "dor": "...", "quem_sofre": "...", "intensidade": 0-10,
  "evidencias": [{"url": "https://...", "trecho": "o que a fonte diz, resumido", "data": "aaaa-mm"}],
  "frequencia": "...", "gambiarra_atual": "...", "custo_da_dor": "tempo/dinheiro perdido",
  "solucoes_existentes": ["nome: por que não resolve"]}]}"""

FORMATO_VALIDACAO = """{"validacao": [{"nome": "nome da ideia", "concorrentes": [{"nome": "...", "url": "...",
  "preco": "...", "lacuna": "o que não resolve"}],
  "canal_validado": true, "prova_canal": ["https://... avaliações na loja, buscas, fórum onde perguntam"],
  "veredito": "oportunidade | concorrencia_resolve | dor_fraca | sem_canal_organico",
  "nota": 0-10, "justificativa": "..."}]}"""


FORMATO_IDEIAS = """{"ideias": [{
  "nome": "...", "dor_id": "D1", "problema": "...", "publico": "...", "solucao": "...",
  "preco_mensal_brl": 0, "por_que_agora": "...", "mvp_em_poucos_dias": "o que entra no MVP",
  "canal_organico": {"tipo": "loja_de_apps | busca_google | loop_viral | diretorio_ou_comunidade",
                     "onde": "nome da loja/termo de busca/mecanismo", "como_o_cliente_acha": "...",
                     "evidencia_url": "https://... prova de que há gente procurando ali"},
  "cobranca_automatica": "como o cliente paga sozinho (checkout, assinatura na loja de apps...)"
}]}"""

CANAIS_ORGANICOS = ("loja_de_apps", "busca_google", "loop_viral", "diretorio_ou_comunidade")

OBJETIVO = ("OBJETIVO DOS DONOS: renda online recorrente que chega sozinha. Sem anúncio pago, sem venda manual, "
            "sem atendimento diário. O cliente encontra o produto por um canal orgânico (loja de apps com demanda "
            "própria, busca no Google com pouca concorrência, loop viral em que cada uso mostra o produto a novos "
            "clientes, diretório/comunidade) e paga sozinho por checkout ou pela loja.")

FORMATO_ARQ = """{
  "stack": "ex: Python + FastAPI + SQLite + HTMX",
  "resumo": "como tudo se encaixa",
  "arquivos": [{"caminho": "app/main.py", "descricao": "o que o arquivo faz", "equipe": "back | front",
                "depende_de": ["outro/arquivo.py"]}],
  "paginas_publicas": ["/", "/entrar"],
  "como_rodar": ["comandos para instalar e rodar na Raspberry"],
  "variaveis_ambiente": ["NOME: para que serve"]
}"""

FORMATO_QA = """{"aprovado": true, "severidade": "nenhuma | baixa | media | alta",
  "problemas": ["descrição objetiva de cada problema"]}"""

FORMATO_ARTE = """{"nota": 0-10, "cara_de_ia": ["o que parece genérico ou feito por IA"],
  "pedidos": ["mudança concreta"], "elogios": ["o que manter"]}"""

FORMATO_PLANO = """{"instrucoes": {"caminho/do/arquivo": "instruções curtas para o pedreiro"}, "riscos": ["..."]}"""

FORMATO_VISTORIA = """{"nota": 0-10, "pedidos": [{"titulo": "...", "detalhe": "como reproduzir e o que esperar",
  "severidade": "alta | media | baixa", "arquivo": "caminho/do/arquivo"}]}"""

FORMATO_REFORMA = """{"reformas": [{"arquivo": "caminho", "instrucoes": ["..."]}],
  "conflitos": [{"tema": "...", "lado_a": "...", "lado_b": "..."}], "descartados": ["pedido e motivo"]}"""

# inspetor -> (tarefa, foco: "front" | "back" | "tudo")
INSPETORES = {
    "testador": ("Teste como 3 personas: (a) dona de loja com pressa no celular, (b) pessoa de 65 anos pouco digital, "
                 "(c) visitante que nunca ouviu falar do produto. Percorra cada fluxo do PRD pelas telas e rotas. "
                 "Aponte onde trava, confunde, falta funcionalidade, texto ou feedback.", "tudo"),
    "seguranca": ("Faça um pentest pelo código e pelas evidências: autenticação, IDOR entre clientes, XSS, CSRF, injeção SQL, "
                  "upload, sessão, força bruta, enumeração de usuários, headers, segredos no código, vazamento em erros. "
                  "Para cada falha, dê a prova de conceito e a correção.", "back"),
    "seo": ("Audite SEO técnico (title, description, canonical, Open Graph, sitemap.xml, robots.txt, dados estruturados, "
            "headings, velocidade) e compatibilidade com Chrome, Safari/iPhone, Firefox, Samsung Internet e Edge "
            "(CSS sem prefixo necessário, inputs de data no Safari, viewport, 100vh no iOS).", "front"),
    "acessibilidade": ("Audite WCAG 2.1 AA: contraste, rótulos, foco visível, navegação por teclado, leitor de tela, "
                       "alvos de toque de 44px, mensagens de erro associadas aos campos.", "front"),
    "artista": ("Vistoria do visual JÁ CONSTRUÍDO: está fiel ao design system? Ficou com cara de IA ou de template? "
                "Peça mudanças concretas de CSS/HTML até ter identidade própria.", "front"),
    "devops": ("Avalie operação na Raspberry Pi 4: memória, conexões abertas, logs, backup, systemd, HTTPS atrás de proxy, "
               "o que acontece se o disco encher ou a energia cair.", "back"),
}


class Empresa:
    def __init__(self, cfg, base: Path):
        self.cfg = cfg
        self.base = base
        self.base.mkdir(parents=True, exist_ok=True)
        self.proj = base / "projeto"
        self.docs = self.proj / "docs"
        self.docs.mkdir(parents=True, exist_ok=True)
        self.mem = Memoria(base / "empresa.db")
        self.llm = LLM(cfg, self.mem)
        self.a = contratar_todos(self.llm, self.mem, cfg)
        self.tribunal = Tribunal(self.a, self.mem, base / "atas", cfg["pipeline"].get("rodadas_tribunal", 1))
        self.p = cfg["pipeline"]

    # ------------------------------------------------------------------ infra
    def checar_parada(self):
        if (self.base / "PARAR").exists():
            raise ParadaSolicitada()

    def etapa(self, nome, func):
        if self.mem.get(f"ok:{nome}"):
            return self.mem.get(f"res:{nome}")
        self.checar_parada()
        self.mem.fase = nome
        self.mem.set("fase_atual", nome)
        self.mem.log("sistema", "etapa", f"Iniciando {nome}")
        res = func()
        self.mem.set(f"res:{nome}", res)
        self.mem.set(f"ok:{nome}", True)
        self.mem.log("sistema", "etapa", f"Concluída {nome}")
        return res

    @staticmethod
    def tem_canal(ideia):
        c = ideia.get("canal_organico") or {}
        return (c.get("tipo") in CANAIS_ORGANICOS and str(c.get("evidencia_url", "")).startswith("http")
                and bool(ideia.get("cobranca_automatica")))

    def salvar_doc(self, nome, texto):
        (self.docs / nome).write_text(texto, encoding="utf-8")

    def caminho_seguro(self, rel):
        """Impede que um agente escreva fora da pasta do projeto."""
        destino = (self.proj / rel).resolve()
        if self.proj.resolve() not in destino.parents:
            raise ValueError(f"Caminho fora do projeto bloqueado: {rel}")
        return destino

    def rodar(self):
        ideia = self.etapa("1_ideacao", self.fase_ideacao)
        prd = self.etapa("2_produto", lambda: self.fase_produto(ideia))
        arq = self.etapa("3_arquitetura", lambda: self.fase_arquitetura(ideia, prd))
        design = self.etapa("4_design", lambda: self.fase_design(prd, arq))
        plano = self.etapa("5_plano_obra", lambda: self.fase_plano_obra(prd, arq))
        self.etapa("6_obra", lambda: self.fase_construcao(prd, arq, design, plano))
        self.etapa("7_vistoria", lambda: self.fase_vistoria(prd, arq, design))
        self.etapa("8_lancamento", lambda: self.fase_lancamento(ideia, prd))
        self.etapa("9_relatorio", lambda: self.fase_relatorio(ideia, arq))
        self.mem.set("fase_atual", "concluido")
        return True

    # ------------------------------------------------------------------ 1. pesquisa -> ideias -> validação -> tribunal
    def fase_ideacao(self):
        """Pesquisa vem ANTES das ideias. Sem dor comprovada com links, não há ideia; sem aprovação, a empresa para."""
        a, p = self.a, self.p
        angulos = self.cfg.get("angulos_pesquisa") or ANGULOS_PADRAO
        descartadas = self.mem.get("ideias_descartadas", None) or list(self.cfg.get("ideias_descartadas", []))
        for ciclo in range(self.mem.get("ciclo_pesquisa", 1), p.get("ciclos_pesquisa", 3) + 1):
            self.checar_parada()
            self.mem.set("ciclo_pesquisa", ciclo)
            angulo = angulos[(ciclo - 1) % len(angulos)]

            # 1) Pesquisador vai a campo (busca real na web)
            k = f"dores:{ciclo}"
            dores = self.mem.get(k)
            if dores is None:
                dores = a["pesquisador"].json(
                    f"Pesquise NA WEB (use a ferramenta de busca, várias vezes) dores REAIS e recentes no ângulo: {angulo}. "
                    "Procure pessoas reclamando com as próprias palavras: Reclame Aqui, Reddit, fóruns, comentários, "
                    "avaliações de 1-2 estrelas de apps, notícias, vagas que revelam trabalho manual repetitivo. "
                    "Para cada dor: quem sofre, evidências (URL + o que a fonte diz, resumido), frequência, gambiarra "
                    "atual, quanto a dor custa, soluções existentes e por que falham. Descarte dores já bem resolvidas "
                    f"por produto barato. Mercado: {self.cfg.get('mercado_alvo', 'Brasil')}.",
                    FORMATO_DORES, f"Ideias já descartadas (não repetir): {descartadas}", 8000, web=True,
                    mock={"dores": [{"id": f"D{i}", "dor": f"dor {i}", "quem_sofre": "x", "intensidade": 8,
                                     "evidencias": [{"url": f"https://exemplo.com/{j}", "trecho": "t", "data": "2026-11"}
                                                    for j in range(3)],
                                     "gambiarra_atual": "planilha", "custo_da_dor": "2h/dia",
                                     "solucoes_existentes": []} for i in range(1, 4)]})
                self.mem.set(k, dores)
            minimo = p.get("min_evidencias_por_dor", 3)
            boas = [d for d in dores.get("dores", [])
                    if len([e for e in d.get("evidencias", []) if str(e.get("url", "")).startswith("http")]) >= minimo]
            self.salvar_doc(f"00_pesquisa_ciclo_{ciclo}.json", json.dumps(dores, ensure_ascii=False, indent=2))
            if not boas:
                self.mem.log("pesquisador", "aviso", f"Ciclo {ciclo}: nenhuma dor com {minimo}+ evidências")
                continue

            # 2) Ideias nascem SÓ das dores comprovadas
            ideias = a["ideias"].json(
                f"{OBJETIVO}\n\nCrie até {p['num_ideias']} ideias de micro-SaaS. Cada ideia DEVE atacar uma dor da lista "
                "(cite dor_id), explicar por que resolve melhor que a gambiarra e as soluções atuais, e dizer o CANAL "
                "ORGÂNICO por onde o cliente chega sozinho, com um link de prova. Ideia que precisa de anúncio pago ou "
                "de vendedor é descartada. Sem dor comprovada, sem ideia. Precisa rodar numa Raspberry Pi 4.",
                FORMATO_IDEIAS, json.dumps({"dores": boas}, ensure_ascii=False), 3500,
                mock={"ideias": [{"nome": f"Ideia {d['id']}", "dor_id": d["id"], "problema": d["dor"],
                                  "publico": "x", "solucao": "s", "preco_mensal_brl": 49,
                                  "por_que_agora": "x", "mvp_em_poucos_dias": "x",
                                  "canal_organico": {"tipo": "loja_de_apps", "onde": "loja X", "como_o_cliente_acha": "busca na loja",
                                                     "evidencia_url": "https://exemplo.com/loja"},
                                  "cobranca_automatica": "assinatura pela loja"} for d in boas]},
            )["ideias"][: p["num_ideias"]]
            ideias = [i for i in ideias if any(i.get("dor_id") == d["id"] for d in boas) and self.tem_canal(i)]

            # 3) Pesquisador volta a campo: existe concorrente que já resolve?
            val = a["pesquisador"].json(
                f"{OBJETIVO}\n\nPara cada ideia: (1) busque NA WEB concorrentes diretos e indiretos (inclusive gringos e "
                "planilhas/templates vendidos); (2) verifique o canal orgânico declarado: existe mesmo gente procurando "
                "ali (avaliações e apps na loja, perguntas em fóruns, termos de busca sem gigantes dominando)? "
                "Marque canal_validado=false se o canal for dominado por grandes, inexistente ou exigir anúncio. "
                "Veredito 'oportunidade' só se a dor é real, nenhuma solução acessível resolve bem E o canal foi validado.",
                FORMATO_VALIDACAO, json.dumps({"ideias": ideias, "dores": boas}, ensure_ascii=False), 5000, web=True,
                mock={"validacao": [{"nome": i["nome"], "concorrentes": [], "canal_validado": True,
                                     "prova_canal": ["https://exemplo.com/avaliacoes"], "veredito": "oportunidade",
                                     "nota": 8 - n, "justificativa": "x"} for n, i in enumerate(ideias)]},
            ).get("validacao", [])
            notas = {v.get("nome"): v for v in val}
            vivas = sorted([i for i in ideias if notas.get(i["nome"], {}).get("veredito") == "oportunidade"
                            and notas[i["nome"]].get("canal_validado") is True],
                           key=lambda i: float(notas[i["nome"]].get("nota", 0) or 0), reverse=True)[:3]
            for i in ideias:
                if i not in vivas:
                    descartadas.append(f"{i['nome']} ({notas.get(i['nome'], {}).get('veredito', 'sem validação')})")
            self.salvar_doc(f"00_ideias_ciclo_{ciclo}.json",
                            json.dumps({"ideias": ideias, "validacao": val}, ensure_ascii=False, indent=2))

            # 4) Tribunal com regra dura
            regra = (f"{OBJETIVO}\nREGRA DO TRIBUNAL: reprove se a dor não tiver evidência real de pessoas reclamando "
                     "(links), se já existir solução boa e barata, se a ideia for genérica, se os clientes só chegarem "
                     "com anúncio pago ou venda manual, ou se a cobrança não for automática. Aprovar exige nota >= "
                     f"{p.get('nota_minima_ideia', 7.5)}.")
            julgadas = []
            for ideia in vivas:
                self.checar_parada()
                dor = next(d for d in boas if d["id"] == ideia["dor_id"])
                material = json.dumps({"ideia": ideia, "dor_com_evidencias": dor, "validacao": notas.get(ideia["nome"])},
                                      ensure_ascii=False, indent=2)
                s = self.tribunal.julgar(f"Ideia {ideia['nome']}", material, "ideias", regra)
                julgadas.append((ideia, dor, s))
            aprovadas = [(i, d, s) for i, d, s in julgadas
                         if Tribunal.aprovado(s) and s["nota"] >= p.get("nota_minima_ideia", 7.5)]
            if aprovadas:
                ideia, dor, s = max(aprovadas, key=lambda x: x[2]["nota"])
                ideia.update(sentenca=s, dor=dor, validacao=notas.get(ideia["nome"]))
                self.salvar_doc("01_ideia_escolhida.json", json.dumps(ideia, ensure_ascii=False, indent=2))
                return ideia
            descartadas += [f"{i['nome']} (tribunal: {s['veredito']} {s['nota']})" for i, _, s in julgadas]
            self.mem.set("ideias_descartadas", descartadas)
        raise IdeiaReprovada(f"Nenhuma ideia aprovada em {p.get('ciclos_pesquisa', 3)} ciclos de pesquisa. "
                             "Nada foi construído. Ajuste 'angulos_pesquisa' no config.json e rode de novo.")

    # ------------------------------------------------------------------ 2. produto
    def fase_produto(self, ideia):
        a = self.a
        ctx = f"IDEIA APROVADA PELO TRIBUNAL:\n{json.dumps(ideia, ensure_ascii=False, indent=2)}"
        tarefa_prd = (
            "Escreva o PRD em markdown: visão, persona, problema, MVP (no máximo 5 funcionalidades), "
            "fora do escopo, jornada do usuário, modelo de cobrança (plano grátis/pago), métricas de sucesso, "
            "requisitos de LGPD. Respeite as condições impostas pelo tribunal."
        )
        prd = a["produto"].falar(tarefa_prd, ctx, 3500, mock="# PRD\n## MVP\n- Funcionalidade 1")
        critica = a["critico"].falar(
            "Critique este PRD: escopo inchado, buracos, o que vai dar errado na prática.",
            f"{ctx}\n\nPRD:\n{prd}", 1500, mock="Crítica: escopo grande demais.",
        )
        prd = a["produto"].falar(
            "Reescreva o PRD completo incorporando as críticas válidas.",
            f"{ctx}\n\nPRD ATUAL:\n{prd}\n\nCRÍTICAS:\n{critica}", 3500, mock="# PRD v2\n## MVP\n- Funcionalidade 1",
        )
        s = self.tribunal.julgar("PRD go-no-go", prd, "produto", ctx)
        if not Tribunal.aprovado(s) or s["condicoes"]:
            prd = a["produto"].falar(
                "Ajuste o PRD para cumprir a sentença do tribunal. Devolva o PRD completo.",
                f"{ctx}\n\nPRD:\n{prd}\n\nSENTENÇA:\n{Tribunal.resumo(s)}", 3500, mock="# PRD v3\n## MVP\n- F1",
            )
        self.salvar_doc("02_PRD.md", prd)
        return prd

    # ------------------------------------------------------------------ 3. arquitetura
    def fase_arquitetura(self, ideia, prd):
        mock = {"stack": "Python stdlib + SQLite", "resumo": "app simples",
                "arquivos": [{"caminho": "README.md", "descricao": "como rodar", "equipe": "back", "depende_de": []},
                             {"caminho": "app/db.py", "descricao": "banco", "equipe": "back", "depende_de": []},
                             {"caminho": "app/main.py", "descricao": "servidor", "equipe": "back", "depende_de": ["app/db.py"]},
                             {"caminho": "app/static/estilo.css", "descricao": "estilos", "equipe": "front", "depende_de": []}],
                "paginas_publicas": ["/"],
                "como_rodar": ["python3 app/main.py"], "variaveis_ambiente": []}
        arq = self.a["arquiteto"].json(
            f"Desenhe a arquitetura do MVP. Restrições: roda numa Raspberry Pi 4 (ARM64, 4-8GB), SQLite, "
            f"poucas dependências, deploy com systemd + Caddy ou Cloudflare Tunnel, autenticação segura, "
            f"pagamentos via link/webhook (Stripe ou Mercado Pago) atrás de variável de ambiente. "
            f"No máximo {self.p['max_arquivos']} arquivos, em ordem de criação (dependências primeiro). "
            "Inclua README.md, requirements/package, .env.example e testes básicos.",
            FORMATO_ARQ, f"PRD:\n{prd}", 4000, mock=mock,
        )
        arq["arquivos"] = arq.get("arquivos", [])[: self.p["max_arquivos"]]
        md = [f"# Arquitetura\n\n**Stack:** {arq.get('stack')}\n\n{arq.get('resumo', '')}\n\n## Arquivos"]
        md += [f"- `{f['caminho']}` — {f.get('descricao', '')}" for f in arq["arquivos"]]
        md += ["\n## Como rodar"] + [f"    {c}" for c in arq.get("como_rodar", [])]
        md += ["\n## Variáveis de ambiente"] + [f"- {v}" for v in arq.get("variaveis_ambiente", [])]
        self.salvar_doc("03_ARQUITETURA.md", "\n".join(md))
        return arq

    # ------------------------------------------------------------------ 4. construção (dev + QA + tribunal)
    @staticmethod
    def extrair_codigo(resp):
        m = re.search(r"===INICIO===\n?(.*?)\n?===FIM===", resp, re.S)
        if m:
            return m.group(1)
        m = re.search(r"```[\w.+-]*\n(.*?)```", resp, re.S)
        return m.group(1) if m else resp

    @staticmethod
    def checagem_sintaxe(caminho, codigo):
        """Checagem estática segura (não executa o código gerado)."""
        try:
            if caminho.endswith(".py"):
                compile(codigo, caminho, "exec")
            elif caminho.endswith(".json"):
                json.loads(codigo)
        except (SyntaxError, ValueError) as e:
            return f"Erro de sintaxe: {e}"
        return None

    def pedreiro(self, f):
        return self.a["pedreiro_front" if f.get("equipe") == "front" else "pedreiro_back"]

    def contexto_obra(self, prd, arq, design, f):
        mapa = "\n".join(f"- {x['caminho']} [{x.get('equipe', 'back')}]: {x.get('descricao', '')}" for x in arq["arquivos"])
        ctx = f"PRD:\n{prd}\n\nSTACK: {arq.get('stack')}\n{arq.get('resumo', '')}\n\nMAPA DE ARQUIVOS:\n{mapa}"
        if f.get("equipe") == "front" or f["caminho"].endswith((".html", ".css", ".js", ".jsx", ".tsx", ".vue")):
            ctx += f"\n\nDESIGN SYSTEM APROVADO PELO ARTISTA (siga à risca):\n{design}"
        return ctx

    def fase_construcao(self, prd, arq, design="", plano=None):
        a = self.a
        plano = plano or {}
        pendencias = self.mem.get("pendencias", [])

        for f in arq["arquivos"]:
            caminho = f["caminho"]
            if self.mem.get(f"arquivo_ok:{caminho}"):
                continue
            self.checar_parada()
            destino = self.caminho_seguro(caminho)

            deps = ""
            for d in f.get("depende_de", [])[:3]:
                try:
                    p = self.caminho_seguro(d)
                    if p.exists():
                        deps += f"\n--- {d} ---\n{p.read_text(encoding='utf-8')[:6000]}\n"
                except ValueError:
                    pass
            ctx = self.contexto_obra(prd, arq, design, f) + (f"\n\nINSTRUÇÕES DO MESTRE DE OBRAS: {plano[caminho]}" if plano.get(caminho) else "")
            ctx += (f"\n\nARQUIVOS JÁ ESCRITOS DOS QUAIS ESTE DEPENDE:{deps}" if deps else "")
            pedido = (f"Escreva o arquivo COMPLETO `{caminho}` ({f.get('descricao', '')}). "
                      "Coloque o conteúdo exato entre as linhas ===INICIO=== e ===FIM===, sem explicações.")
            codigo = self.extrair_codigo(self.pedreiro(f).falar(
                pedido, ctx, 6000, mock=f"===INICIO===\n# {caminho}\nprint('ok')\n===FIM==="))

            revisao = None
            for tentativa in range(self.p["max_correcoes"] + 1):
                erro = self.checagem_sintaxe(caminho, codigo)
                revisao = a["qa"].json(
                    f"Revise o arquivo `{caminho}`. Só reprove por problemas reais (bug, segurança, não cumpre o PRD)."
                    + (f"\nA checagem automática encontrou: {erro}" if erro else ""),
                    FORMATO_QA, f"{ctx}\n\nARQUIVO `{caminho}`:\n{codigo}", 1500,
                    mock={"aprovado": True, "severidade": "nenhuma", "problemas": []},
                )
                if erro:
                    revisao["aprovado"] = False
                    revisao.setdefault("problemas", []).insert(0, erro)
                if revisao.get("aprovado"):
                    break
                if tentativa < self.p["max_correcoes"]:
                    codigo = self.extrair_codigo(self.pedreiro(f).falar(
                        pedido + "\nCorrija estes problemas apontados pelo QA:\n- " + "\n- ".join(revisao.get("problemas", [])),
                        f"{ctx}\n\nVERSÃO ANTERIOR:\n{codigo}", 6000,
                        mock=f"===INICIO===\n# {caminho}\nprint('ok')\n===FIM===",
                    ))

            if not revisao.get("aprovado"):
                s = self.tribunal.julgar(
                    f"Disputa no arquivo {caminho}", codigo, self.pedreiro(f).chave,
                    "QA reprovou. Problemas:\n- " + "\n- ".join(revisao.get("problemas", [])),
                )
                if not Tribunal.aprovado(s):
                    pendencias.append({"arquivo": caminho, "problemas": revisao.get("problemas", []),
                                       "sentenca": s.get("fundamentacao", "")})
                    self.mem.set("pendencias", pendencias)

            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_text(codigo, encoding="utf-8")
            self.mem.set(f"arquivo_ok:{caminho}", True)
            self.mem.log(self.pedreiro(f).chave, "arquivo", caminho)
        return {"arquivos": len(arq["arquivos"]), "pendencias": pendencias}

    # ------------------------------------------------------------------ 4. design (designer x artista)
    def fase_design(self, prd, arq):
        a = self.a
        ctx = f"PRD:\n{prd}\n\nSTACK: {arq.get('stack')}"
        design = a["designer"].falar(
            "Crie o DESIGN SYSTEM em markdown: 1) conceito visual numa frase, ligado ao tema do produto (uma metáfora, "
            "não 'moderno e limpo'); 2) paleta com hex e contraste AA; 3) tipografia (fontes do sistema ou auto-hospedadas, "
            "sem CDN); 4) espaçamento e grid; 5) componentes (botão, campo, lista, alerta, tabela, navegação) com CSS pronto; "
            "6) layout de cada tela do MVP, celular primeiro; 7) tom de voz e microcopy. Ícones em SVG inline, nunca emoji.",
            ctx, 5000, mock="# Design system\nConceito: carimbo de cartório.")
        limiar = self.p.get("nota_minima_arte", 8)
        juri = {}
        for rodada in range(1, self.p.get("rodadas_arte", 3) + 1):
            self.checar_parada()
            juri = a["artista"].json(
                "Julgue este design system. Seja exigente: nota 8+ só com identidade própria, coerente com o tema, "
                "e nada com cara de template ou de IA. Liste exatamente o que soa genérico e o que mudar.",
                FORMATO_ARTE, f"{ctx}\n\nDESIGN:\n{design}", 1500,
                mock={"nota": 8.5, "cara_de_ia": [], "pedidos": [], "elogios": ["conceito forte"]})
            self.salvar_doc(f"04_arte_rodada_{rodada}.json", json.dumps(juri, ensure_ascii=False, indent=2))
            if float(juri.get("nota", 0) or 0) >= limiar:
                break
            design = a["designer"].falar(
                "Refaça o design system COMPLETO atendendo ao parecer do diretor de arte.",
                f"{ctx}\n\nDESIGN ATUAL:\n{design}\n\nPARECER DO ARTISTA:\n{json.dumps(juri, ensure_ascii=False)}",
                5000, mock="# Design system v2")
        else:  # artista não aprovou em N rodadas -> tribunal decide (artista acusa, designer defende)
            s = self.tribunal.julgar("Design system", design, "designer",
                                     f"Último parecer do artista: {json.dumps(juri, ensure_ascii=False)}",
                                     promotor="artista", perito="testador")
            if s["condicoes"]:
                design += "\n\n## Condições do tribunal\n" + "\n".join(f"- {c}" for c in s["condicoes"])
        self.salvar_doc("04_DESIGN.md", design)
        return design

    # ------------------------------------------------------------------ 5. plano de obra
    def fase_plano_obra(self, prd, arq):
        plano = self.a["mestre_obras"].json(
            "Monte o plano de obra: para cada arquivo, 1 a 3 instruções curtas para o pedreiro (o que não pode faltar, "
            "como se conecta com os outros, armadilhas). Aponte riscos de integração.",
            FORMATO_PLANO, f"PRD:\n{prd}\n\nPLANTA:\n{json.dumps(arq, ensure_ascii=False, indent=2)}", 3000,
            mock={"instrucoes": {}, "riscos": []})
        self.salvar_doc("05_PLANO_DE_OBRA.json", json.dumps(plano, ensure_ascii=False, indent=2))
        return plano.get("instrucoes", {})

    # ------------------------------------------------------------------ 7. vistoria (ciclo de melhorias)
    def material_vistoria(self, arq, foco):
        textos, total, limite = [], 0, self.p.get("limite_contexto_vistoria", 60000)
        for f in arq["arquivos"]:
            if foco != "tudo" and f.get("equipe", "back") != foco:
                continue
            try:
                p = self.caminho_seguro(f["caminho"])
            except ValueError:
                continue
            if not p.exists():
                textos.append(f"--- {f['caminho']} (ARQUIVO NÃO EXISTE)")
                continue
            t = p.read_text(encoding="utf-8", errors="replace")[:12000]
            if total + len(t) > limite:
                textos.append(f"--- {f['caminho']} (omitido por tamanho)")
                continue
            textos.append(f"--- {f['caminho']} ---\n{t}")
            total += len(t)
        return "\n".join(textos)

    def fase_vistoria(self, prd, arq, design):
        a, p = self.a, self.p
        arq = self.mem.get("arq_vistoria", arq)
        hist = self.mem.get("vistoria_hist", [])
        rodadas = p.get("rodadas_vistoria", 3)
        aprovada = False
        for rodada in range(self.mem.get("vistoria_rodada", 1), rodadas + 1):
            self.checar_parada()
            self.mem.set("vistoria_rodada", rodada)

            with vistoria_app.AppEmTeste(self.cfg.get("vistoria"), self.proj) as url:
                achados = sondas.checar_site(url, arq.get("paginas_publicas") or ["/"]) if url else []
            evid = (sondas.resumo(achados) if url else
                    "Sondas automáticas não rodaram (app não estava no ar; veja 'vistoria' no config.json). Avalie pelo código.")

            pedidos, notas = [], {}
            for chave, (tarefa, foco) in INSPETORES.items():
                k = f"vistoria:{rodada}:{chave}"
                r = self.mem.get(k)
                if r is None:
                    self.checar_parada()
                    ctx = f"PRD:\n{prd}\n\n" + (f"DESIGN SYSTEM:\n{design}\n\n" if foco != "back" else "")
                    ctx += f"{evid}\n\nCÓDIGO:\n{self.material_vistoria(arq, foco)}"
                    r = a[chave].json(
                        tarefa + " Só peça o que realmente importa, não invente problema. Diga qual arquivo alterar.",
                        FORMATO_VISTORIA, ctx, 2500,
                        mock={"nota": 8 if rodada > 1 else 6, "pedidos": [] if rodada > 1 else [
                            {"titulo": f"Melhoria pedida por {chave}", "detalhe": "x", "severidade": "media",
                             "arquivo": "app/main.py"}]})
                    self.mem.set(k, r)
                notas[chave] = float(r.get("nota", 0) or 0)
                for ped in r.get("pedidos", []):
                    pedidos.append({**ped, "inspetor": a[chave].rotulo})
            for ach in achados:
                if ach["severidade"] in ("alta", "media"):
                    pedidos.append({"titulo": ach["achado"], "detalhe": f"Página {ach['pagina']} ({ach['area']})",
                                    "severidade": ach["severidade"], "arquivo": "", "inspetor": "Sondas automáticas"})

            altas = [x for x in pedidos if x.get("severidade") == "alta"]
            medias = [x for x in pedidos if x.get("severidade") == "media"]
            self.salvar_doc(f"07_VISTORIA_rodada_{rodada}.md", self.laudo_vistoria(rodada, notas, pedidos, evid))
            hist.append({"rodada": rodada, "notas": notas, "altas": len(altas), "medias": len(medias)})
            self.mem.set("vistoria_hist", hist)

            if not altas and len(medias) <= p.get("max_medias_aceitas", 3) and min(notas.values()) >= p.get("nota_minima_vistoria", 7):
                aprovada = True
                break
            if rodada == rodadas:
                pend = self.mem.get("pendencias", [])
                pend += [{"arquivo": x.get("arquivo") or "-", "problemas": [f"{x['inspetor']}: {x['titulo']}"]} for x in altas]
                self.mem.set("pendencias", pend)
                break
            arq = self.reformar(prd, arq, design, pedidos, rodada)
            self.mem.set("arq_vistoria", arq)
        return {"aprovada": aprovada, "historico": hist}

    def laudo_vistoria(self, rodada, notas, pedidos, evid):
        nomes = {k: self.a[k].rotulo for k in notas}
        linhas = [f"# Vistoria — rodada {rodada}", "", "## Notas"]
        linhas += [f"- {nomes[k]}: **{v}/10**" for k, v in notas.items()]
        linhas += ["", "## Pedidos de melhoria"]
        ordem = {"alta": 0, "media": 1, "baixa": 2}
        for x in sorted(pedidos, key=lambda x: ordem.get(x.get("severidade"), 3)):
            linhas.append(f"- **[{x.get('severidade', '?').upper()}]** {x.get('titulo')} — _{x['inspetor']}_"
                          f"{(' · `' + x['arquivo'] + '`') if x.get('arquivo') else ''}  \n  {x.get('detalhe', '')}")
        return "\n".join(linhas + ["", "## Evidências automáticas", evid])

    def reformar(self, prd, arq, design, pedidos, rodada):
        a = self.a
        plano = a["mestre_obras"].json(
            "Você recebeu os pedidos da vistoria. Agrupe por arquivo, priorize (altas primeiro), descarte duplicados "
            "ou o que contraria o PRD, e aponte conflitos entre inspetores (ex.: SEO x design) para o tribunal.",
            FORMATO_REFORMA, f"PRD:\n{prd}\n\nARQUIVOS: {[f['caminho'] for f in arq['arquivos']]}\n\n"
                             f"PEDIDOS:\n{json.dumps(pedidos, ensure_ascii=False, indent=1)}", 3000,
            mock={"reformas": [{"arquivo": "app/main.py", "instrucoes": ["aplicar melhorias"]}], "conflitos": [], "descartados": []})
        self.salvar_doc(f"07_REFORMA_rodada_{rodada}.json", json.dumps(plano, ensure_ascii=False, indent=2))

        decisoes = ""
        for c in plano.get("conflitos", [])[:2]:
            s = self.tribunal.julgar(f"Conflito na vistoria: {c.get('tema', '')}", json.dumps(c, ensure_ascii=False),
                                     "mestre_obras", promotor="critico", perito="testador")
            decisoes += f"\n- {c.get('tema')}: {s.get('fundamentacao')} {'; '.join(s.get('condicoes', []))}"

        por_caminho = {f["caminho"]: f for f in arq["arquivos"]}
        for ref in plano.get("reformas", [])[: self.p.get("max_reformas_por_rodada", 8)]:
            self.checar_parada()
            caminho = ref.get("arquivo", "")
            try:
                destino = self.caminho_seguro(caminho)
            except ValueError:
                continue
            f = por_caminho.get(caminho)
            if not f:  # arquivo novo pedido pela vistoria (ex.: robots.txt, sitemap.xml)
                front = caminho.endswith((".html", ".css", ".js", ".svg", ".txt", ".xml", ".webmanifest"))
                f = {"caminho": caminho, "descricao": "criado na vistoria", "equipe": "front" if front else "back"}
                arq["arquivos"].append(f)
                por_caminho[caminho] = f
            atual = destino.read_text(encoding="utf-8", errors="replace") if destino.exists() else "(arquivo novo)"
            pedido = (f"Reforma no arquivo `{caminho}`. Aplique TODAS as instruções sem quebrar o que já funciona e devolva "
                      "o arquivo COMPLETO entre ===INICIO=== e ===FIM===.\nInstruções:\n- " + "\n- ".join(ref.get("instrucoes", []))
                      + (f"\n\nDecisões do tribunal:{decisoes}" if decisoes else ""))
            ctx = self.contexto_obra(prd, arq, design, f) + f"\n\nVERSÃO ATUAL:\n{atual}"
            novo = self.extrair_codigo(self.pedreiro(f).falar(pedido, ctx, 6000,
                                                              mock=f"===INICIO===\n# {caminho} v{rodada + 1}\nprint('ok')\n===FIM==="))
            erro = self.checagem_sintaxe(caminho, novo)
            if erro:  # 1 nova tentativa; se continuar quebrado, mantém a versão anterior
                novo = self.extrair_codigo(self.pedreiro(f).falar(pedido + f"\nSua versão tinha: {erro}. Corrija.", ctx, 6000))
                if self.checagem_sintaxe(caminho, novo):
                    self.mem.log("mestre_obras", "aviso", f"Reforma de {caminho} descartada (sintaxe quebrada)")
                    continue
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_text(novo, encoding="utf-8")
            self.mem.log(self.pedreiro(f).chave, "reforma", f"{caminho} (rodada {rodada})")
        return arq

    # ------------------------------------------------------------------ 8. lançamento
    def fase_lancamento(self, ideia, prd):
        ctx = f"IDEIA:\n{json.dumps(ideia, ensure_ascii=False)}\n\nPRD:\n{prd}"
        g = self.a["growth"]
        landing = g.falar("Escreva o texto completo da landing page (headline, sub, benefícios, FAQ, CTA).",
                          ctx, 2500, mock="# Landing\nHeadline")
        plano = g.falar(
            "Escreva: (1) tabela de preços com plano grátis e pagos em R$; (2) plano de lançamento de 30 dias "
            "com canais orgânicos baratos; (3) checklist do que os donos humanos precisam fazer antes de cobrar "
            "(CNPJ/MEI, termos de uso, política de privacidade LGPD, conta no gateway de pagamento). "
            "PROIBIDO anúncio pago e venda manual: o plano usa só o canal orgânico da ideia (ficha na loja de apps, "
            "páginas de SEO, loop viral, diretórios).",
            ctx, 3000, mock="# Plano\n- MEI",
        )
        critica = self.a["critico"].falar("Aponte promessas exageradas ou ilegais nesses textos.",
                                          f"{landing}\n\n{plano}", 1000, mock="Sem problemas graves.")
        self.salvar_doc("04_LANDING.md", landing)
        self.salvar_doc("05_PRECOS_E_LANCAMENTO.md", plano + "\n\n---\n## Revisão da Crítica\n" + critica)
        return True

    # ------------------------------------------------------------------ 9. relatório matinal
    def fase_relatorio(self, ideia, arq):
        pend = self.mem.get("pendencias", [])
        fatos = [
            f"# Relatório matinal — {agora()}",
            f"**Produto escolhido:** {ideia.get('nome')} — {ideia.get('solucao', '')}",
            f"**Veredito do tribunal:** {ideia.get('sentenca', {}).get('veredito')} "
            f"(nota {ideia.get('sentenca', {}).get('nota')})",
            f"**Stack:** {arq.get('stack')}",
            f"**Arquivos criados:** {len(arq['arquivos'])} em `projeto/`",
            f"**Gasto com API:** US$ {self.mem.gasto_total():.2f}",
            "",
            "## Pendências que precisam de olho humano",
        ]
        fatos += [f"- `{p['arquivo']}`: {'; '.join(p['problemas'])[:300]}" for p in pend] or ["- Nenhuma"]
        fatos += [
            "",
            "## Antes de colocar no ar (obrigatório, feito por humanos)",
            "- Ler o código e rodar os testes em `projeto/`",
            "- Revisar termos de uso e política de privacidade",
            "- Criar conta no gateway de pagamento e colocar as chaves no `.env`",
            "- Publicar (Cloudflare Tunnel/Caddy) e fazer backup do SQLite",
        ]
        recado = self.a["ceo"].falar(
            "Escreva um recado curto (até 6 linhas) para os donos: o que foi feito e as 3 próximas ações.",
            "\n".join(fatos), 400, mock="Bom dia! O MVP está pronto para revisão.",
        )
        texto = "\n".join(fatos) + "\n\n## Recado da CEO\n" + recado + "\n"
        (self.base / "RELATORIO_MATINAL.md").write_text(texto, encoding="utf-8")
        return True
