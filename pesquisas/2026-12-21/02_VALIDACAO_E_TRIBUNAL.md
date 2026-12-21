# Validação de concorrência + Tribunal — 21/12/2026

## Ideias geradas pelo Caio (só a partir das dores com prova)

| Ideia | Dor | Concorrentes encontrados por Rui | Veredito do pesquisador |
|---|---|---|---|
| Checklist NR-1 para PMEs | D1 | Módulo NR-1 da Sólides (líder em RH de PME), avaliação psicossocial do Wellhub sem custo extra para clientes, Indexmed, kits prontos na Hotmart | `concorrencia_resolve` |
| Agenda e cobrança do instrutor autônomo | D2 | App gratuito do governo **CNH do Brasil**, com perfil, busca por localização, avaliações e contato por WhatsApp | `concorrencia_resolve` |
| Emissor NFS-e "que não cai" | D3 | Emissores e ERPs já estabelecidos; a instabilidade é do lado do governo | `concorrencia_resolve` |
| Nota automática do MEI no Pix | D4 | Dor derrubada pela regra do CGSN; Asaas e Mercado Pago já emitem nota quando o pagamento entra | `dor_fraca` |
| Nota de aluguel para locador PF | D6 | Imobiliárias, contadores e holdings | `dor_fraca` (público pequeno) |
| **Dupla Nota**: um registro por atendimento → NFS-e + Receita Saúde + resumo do carnê-leão | **D5** | Contabilidades online (Contabilizei, Agilize) empurram para abrir empresa. Sistemas de consultório integram com o Receita Saúde (que ganhou emissão em lote), mas a NFS-e do CNPJ técnico ainda é novidade. Calculadoras de carnê-leão (Move) cobrem só o IR. **Nenhuma solução encontrada que una os três para o autônomo solo.** | `oportunidade` (nota 7,5) |

---

## Ata — Ideia "Dupla Nota"

**Acusação (Vera):**
1. A obrigação começa em 11 dias. Os grandes sistemas de consultório (agenda + prontuário) vão adicionar a NFS-e rapidamente. A janela pode ser curta.
2. Emitir NFS-e por API exige **certificado digital A1** do profissional. Guardar a chave privada de terceiros numa Raspberry é risco sério.
3. Não está confirmado se o lote do Receita Saúde aceita envio por sistema de terceiro sem convênio. Se não aceitar, a "dupla emissão automática" vira meia emissão.
4. A dor ainda é **antecipada**: as reclamações vêm de contadores e da imprensa. A primeira reclamação real em primeira pessoa só vai aparecer quando a primeira semana de janeiro doer.

**Defesa (Caio):**
1. O público é o profissional **solo** (um psicólogo com 25 a 40 sessões por semana). Ele não paga um sistema de consultório completo de R$ 150 a R$ 300 por mês só para emitir nota. Um produto focado de R$ 29 a R$ 39 por mês cabe no bolso.
2. Certificado: o MVP pode começar no **modo assistido**. O sistema monta tudo, o profissional confere e o envio é feito pelo Emissor Nacional com um toque. O envio automático com A1 fica como opção posterior, com cofre criptografado.
3. Mesmo sem API do Receita Saúde, gerar o arquivo de lote pronto já elimina a digitação dupla.
4. A dor não é especulação: a lei e os decretos estão publicados, a Receita abriu o cadastro e o Conselho Federal de Psicologia já orientou a categoria.

**Laudo pericial (Rui):**
- Tamanho: centenas de milhares de profissionais de saúde atendem no CPF (SUPOSIÇÃO, a validar com dados dos conselhos).
- Disposição a pagar: média-alta. O custo da alternativa (contador ou abrir PJ) passa de R$ 150 por mês.
- Concorrência direta específica: **não encontrada** em 21/12/2026. Risco de entrada dos grandes em 3 a 6 meses.
- Razão: as duas partes têm pontos válidos. A acusação acerta sobre o certificado e o Receita Saúde.

### Sentença (Juíza Marta)
**Veredito: APROVADO_COM_CONDICOES — nota 7,6/10**

É a única ideia do dia com dor documentada, data de início, repetição (todo atendimento) e nenhuma solução focada encontrada. Ela não é genérica: tem persona, obrigação e momento definidos.

**Condições obrigatórias antes de qualquer linha de código:**
1. **Prova de demanda em 7 dias:** landing page com lista de espera. Meta: 50 inscritos de profissionais de saúde PF, ou 10 conversas reais em que o profissional descreve a dor com as próprias palavras. Sem isso, a ideia volta ao tribunal.
2. **Confirmar a viabilidade técnica:** (a) o lote do Receita Saúde aceita arquivo ou integração de terceiros? (b) a NFS-e do CNPJ técnico pela API exige A1? Documentar com links oficiais.
3. **MVP em modo assistido.** Nada de guardar certificado digital na primeira versão.
4. **Nunca dar conselho tributário.** O simulador "PF com CNPJ técnico × abrir PJ" é educativo e manda para o contador.
5. **Foco em uma categoria primeiro:** psicólogos (conselho organizado, alto volume de sessões, comunidades ativas).
