# Empresa IA: 20 agentes que pesquisam, julgam, constroem e vistoriam um SaaS

Roda numa Raspberry Pi 4 (Python puro, sem pip). O cérebro é misto: Claude API para o trabalho pesado,
com **busca real na web** para pesquisa, e Ollama local para tarefas leves.

## Organograma

| Departamento | Agentes |
|---|---|
| Diretoria | **Helena**, CEO (escreve o relatório matinal) |
| Estratégia | **Rui**, Pesquisador (vai a campo primeiro) · **Caio**, Ideias · **Vera**, Crítica/promotora · **Juíza Marta** |
| Produto | **Lia**, Gerente de Produto · **Sofia**, Redatora de UX |
| Projeto | **Otto**, Arquiteto · **Bia**, Designer UI/UX · **Téo**, Diretor de Arte (veta "cara de IA") |
| Obra | **Jonas**, Mestre de Obras · **Bruno**, Pedreiro de Backend · **Davi**, Pedreiro de Frontend · **Paulo**, DevOps |
| Vistoria | **Nina**, Revisora de Código · **Lúcia**, Testadora de Usuário · **Rafa**, Pentester · **Marcos**, SEO e Navegadores · **Iara**, Acessibilidade |
| Mercado | **Duda**, Growth |

## Como a empresa trabalha

```
1. PESQUISA ──► 2. IDEIAS ──► 3. VALIDAÇÃO ──► 4. TRIBUNAL ──┬─► reprovou tudo? novo ângulo (até 3 ciclos) ─► PARA, nada é construído
   Rui busca      Caio só cria     Rui volta à web   acusação x defesa  │
   na web dores   a partir das     e procura         perito e sentença  └─► aprovou (nota ≥ 7,5)
   com 3+ links   dores (cita      concorrentes                                │
   de prova       dor_id)                                                      ▼
5. PRD (Lia + Vera + tribunal) ─► 6. PLANTA (Otto) ─► 7. DESIGN (Bia ⇄ Téo até nota 8) ─► 8. PLANO DE OBRA (Jonas)
   ─► 9. OBRA (pedreiros + revisão da Nina) ─► 10. VISTORIA ⇄ REFORMA (até 3 rodadas) ─► 11. LANÇAMENTO ─► 12. RELATÓRIO
```

**Regras duras:**
- A pesquisa vem **antes** da ideia. Dor sem pelo menos 3 links de evidência é descartada.
- A ideia que não cita uma dor comprovada é ignorada.
- Se já existe solução boa e barata, o pesquisador marca `concorrencia_resolve` e a ideia morre.
- Se nenhuma ideia passar no tribunal, **a empresa para e não constrói nada**.
- As ideias descartadas ficam em `config.json → ideias_descartadas` e nunca voltam.

**Vistoria:** a cada rodada, testadora, pentester, SEO, acessibilidade, artista e DevOps dão nota e pedidos de
melhoria. Sondas automáticas fazem checagens objetivas por HTTP: headers de segurança, cookies, title, description,
Open Graph, viewport, alt e label, robots e sitemap, vazamento de erro. O mestre de obras prioriza, os pedreiros
reformam e conflitos entre inspetores vão ao tribunal. A vistoria termina quando não há pedido de severidade alta
e todas as notas chegam a 7 ou mais.

## Rodar

```bash
python3 -m unittest discover -s tests -v       # testes (modo simulado, custo zero)
EMPRESA_MOCK=1 python3 app/main.py rodar       # ensaio completo sem gastar API
export ANTHROPIC_API_KEY=...                   # nunca cole a chave em chat
python3 app/main.py rodar                      # para valer
python3 app/main.py status | parar | continuar
```

Na Raspberry Pi: `bash deploy/instalar_pi.sh` (instala como serviço systemd e no modo noturno dorme quando bate o limite diário).

## Ver o que está sendo criado: Diário de Obra

```bash
python3 app/main.py painel                        # abra http://127.0.0.1:8090 na própria Pi
PAINEL_SENHA=uma-senha-forte python3 app/main.py painel --rede   # abre na rede de casa (celular, notebook)
```

Ele mostra a linha de produção, quem está trabalhando agora, a ideia aprovada e as condições do tribunal,
as ideias reprovadas, as notas da vistoria, o gasto da API, as atas, os documentos e o diário com as últimas ações.
A página se atualiza sozinha a cada 15 s. É só leitura: o painel não consegue mudar nada na empresa.

## Config (`app/config.json`)
- `orcamento`: teto em US$ por dia e total (a busca na web custa ~US$ 0,01 por busca).
- `angulos_pesquisa`: onde o pesquisador procura dores.
- `pipeline`: ciclos de pesquisa, nota mínima da ideia, rodadas de arte e de vistoria.
- `vistoria.executar_app`: **desligado** por padrão. Quando ligado, sobe o app gerado sem a chave da API,
  com limite de memória e CPU, só durante a vistoria. Alternativa mais segura: suba o app você mesmo e preencha `url_existente`.

## Segurança
Os agentes só escrevem dentro de `dados/projeto/`. O código gerado nunca roda sem você ligar a opção.
Nada é publicado, cobrado ou enviado sem os donos humanos.
