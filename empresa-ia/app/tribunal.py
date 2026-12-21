"""Tribunal dos agentes: acusação x defesa, perito, réplica e sentença da juíza.

Cada julgamento gera uma ata em markdown na pasta atas/ (leitura boa para o café da manhã).
"""
import json
import re

from memoria import agora

FORMATO_SENTENCA = """{
  "veredito": "APROVADO | APROVADO_COM_CONDICOES | REPROVADO",
  "nota": 0-10,
  "fundamentacao": "3 a 6 frases explicando a decisão",
  "condicoes": ["mudanças obrigatórias, se houver"]
}"""


class Tribunal:
    def __init__(self, agentes, mem, pasta_atas, rodadas=1):
        self.a = agentes
        self.mem = mem
        self.pasta = pasta_atas
        self.pasta.mkdir(parents=True, exist_ok=True)
        self.rodadas = rodadas

    def julgar(self, caso, material, defensor="ideias", contexto="", promotor="critico", perito="pesquisador"):
        """Julga um caso. `defensor`/`promotor`/`perito` são chaves de agentes (ex.: artista acusa, designer defende)."""
        promotora, defesa, perito, juiza = self.a[promotor], self.a[defensor], self.a[perito], self.a["juiz"]
        autos = f"CASO EM JULGAMENTO: {caso}\n\nMATERIAL:\n{material}\n\n{contexto}".strip()
        ata = [f"# Ata do Tribunal — {caso}", f"_Sessão aberta em {agora()}_", ""]

        acusacao = promotora.falar(
            "Você é a PROMOTORA. Apresente a acusação: os 3 a 5 motivos mais fortes para REPROVAR. "
            "Seja específica e honesta; se for bom, admita, mas aponte o maior risco.",
            autos, 900, mock="Acusação: mercado concorrido e risco de baixa retenção.",
        )
        ata += [f"## Acusação — {promotora.rotulo}", acusacao, ""]

        defesa_txt = defesa.falar(
            "Você é a DEFESA. Responda ponto a ponto à acusação e mostre por que deve ser APROVADO. "
            "Proponha ajustes concretos que neutralizem os riscos.",
            f"{autos}\n\nACUSAÇÃO:\n{acusacao}", 900, mock="Defesa: nicho específico, MVP barato, pagamento recorrente.",
        )
        ata += [f"## Defesa — {defesa.rotulo}", defesa_txt, ""]

        laudo = perito.falar(
            "Você é o PERITO imparcial. Dê um laudo curto: tamanho de mercado (estimado), disposição a pagar, "
            "concorrentes prováveis e quem tem razão em cada ponto. Marque estimativas como SUPOSIÇÃO.",
            f"{autos}\n\nACUSAÇÃO:\n{acusacao}\n\nDEFESA:\n{defesa_txt}", 900,
            mock="Laudo: demanda moderada (SUPOSIÇÃO), ticket de R$ 49/mês plausível.",
        )
        ata += [f"## Laudo pericial — {perito.rotulo}", laudo, ""]

        debate = f"ACUSAÇÃO:\n{acusacao}\n\nDEFESA:\n{defesa_txt}\n\nLAUDO:\n{laudo}"
        for i in range(self.rodadas - 1):
            replica = promotora.falar("Réplica curta da PROMOTORA.", f"{autos}\n\n{debate}", 500, mock="Réplica.")
            treplica = defesa.falar("Tréplica curta da DEFESA.", f"{autos}\n\n{debate}\n\nRÉPLICA:\n{replica}", 500,
                                    mock="Tréplica.")
            debate += f"\n\nRÉPLICA {i+1}:\n{replica}\n\nTRÉPLICA {i+1}:\n{treplica}"
            ata += [f"## Réplica {i+1}", replica, "", f"## Tréplica {i+1}", treplica, ""]

        sentenca = juiza.json(
            "Você é a JUÍZA. Avalie os autos e o debate e profira a sentença. Use APROVADO_COM_CONDICOES "
            "quando der para salvar com mudanças objetivas.",
            FORMATO_SENTENCA, f"{autos}\n\n{debate}", 1200,
            mock={"veredito": "APROVADO_COM_CONDICOES", "nota": 7.5,
                  "fundamentacao": "Viável com foco no nicho.", "condicoes": ["Começar só com 1 funcionalidade"]},
        )
        sentenca.setdefault("veredito", "REPROVADO")
        sentenca.setdefault("condicoes", [])
        try:
            sentenca["nota"] = float(sentenca.get("nota", 0))
        except (TypeError, ValueError):
            sentenca["nota"] = 0.0

        ata += [
            f"## Sentença — {juiza.rotulo}",
            f"**Veredito:** {sentenca['veredito']}  ",
            f"**Nota:** {sentenca['nota']}/10",
            "",
            str(sentenca.get("fundamentacao", "")),
            "",
        ]
        if sentenca["condicoes"]:
            ata += ["**Condições:**"] + [f"- {c}" for c in sentenca["condicoes"]]
        nome = re.sub(r"[^a-zA-Z0-9]+", "_", caso)[:60].strip("_")
        n = len(list(self.pasta.glob("*.md"))) + 1
        (self.pasta / f"{n:03d}_{nome}.md").write_text("\n".join(ata), encoding="utf-8")
        self.mem.log("juiz", "sentenca", {"caso": caso, **sentenca})
        return sentenca

    @staticmethod
    def aprovado(sentenca):
        return sentenca["veredito"] in ("APROVADO", "APROVADO_COM_CONDICOES")

    @staticmethod
    def resumo(sentenca):
        return json.dumps(sentenca, ensure_ascii=False, indent=2)
