# Ciclo 3: regra nova "renda sem anúncio" (21/12/2026)

**Objetivo dos donos:** renda online recorrente que chega sozinha. Sem anúncio pago, sem venda manual e sem
atendimento diário. O cliente encontra o produto num canal orgânico e paga sozinho.

## Rejulgamento da Dupla Nota → ❌ REPROVADA
- **Canal declarado:** busca no Google ("CNPJ técnico psicólogo").
- **Validação do canal:** falhou. Nas buscas feitas hoje, os primeiros resultados eram de grandes contabilidades
  (Contabilizei, Agilize e outras) com guias completos. Não há loja de apps onde o psicólogo procure isso, e não há
  loop viral, porque o paciente que recebe a nota não leva o produto a outro profissional.
- **Conclusão:** conseguir clientes exigiria abordar um a um, o que é venda manual. Viola a regra.

## Estratégia do ciclo: lojas de apps
Uma loja de apps resolve as duas pontas da regra. O lojista **procura** a solução dentro da plataforma que já usa,
e a plataforma **cobra** sozinha, todo mês, na fatura dele. O pesquisador procurou dores em lojas de apps de
plataformas usadas por negócios brasileiros (Shopify, Nuvemshop, Bling, Mercado Livre).

### D7. Desconto no Pix no checkout da Shopify
- **Dor:** comprovada. Vários tópicos na comunidade da Shopify com lojistas frustrados; um diz ter migrado de
  plataforma por causa disso.
  - https://community.shopify.com/t/aplicar-desconto-para-pagamentos-em-pix-no-checkout/267298
  - https://community.shopify.com/t/descontos-por-metodo-de-pagamento-como-pix-e-boleto/369321
  - https://community.shopify.com/t/desconto-por-metodo-de-pagamento-pix-e-boleto/363534
- **Concorrência:** Scala (grátis, 5.0, 38 avaliações), SavePay Pix (grátis), Vindi Advanced (grátis).
  - https://apps.shopify.com/scala-desconto-pix-e-boleto
  - https://apps.shopify.com/discount-by-payment-method
- **Trava técnica:** a forma de pagamento escolhida não chega à função de desconto da Shopify.
  - https://community.shopify.com/t/discount-based-on-the-payment-method/414078
- **Veredito do pesquisador:** `concorrencia_resolve`. Apps gratuitos contornam o problema e o teto técnico é da plataforma.

### D8. Integração Shopify ↔ Bling quebrada ⭐
- **Quem sofre:** lojistas brasileiros na Shopify que usam o Bling (um dos ERPs mais usados por pequenos e-commerces)
  para nota fiscal, estoque e etiquetas.
- **Dor (palavras dos próprios lojistas, em avaliações do app oficial):**
  - a nota é gerada no Bling, mas os dados fiscais não chegam à Shopify, e não há log de erro (jan/2026);
  - a exportação automática não atualiza preços e dá erro com frequência;
  - pedido cancelado na Shopify não volta para o Bling;
  - dados importados nos campos errados, obrigando a digitar a nota à mão;
  - app desatualizado, causando problemas no estoque.
  - Fonte: https://apps.shopify.com/app76902/reviews (nota cerca de 2,0; 38% das avaliações com 1 estrela)
- **Mais evidências:**
  - https://oailton.dev/artigos/erp-que-integra-com-shopify-e-nuvemshop — app do Bling com nota baixa na Shopify; SKU divergente duplica produto.
  - https://base.com/pt-BR/blog/integracao-shopify-erp/ — não há integração nativa completa; o caminho é um conector ou hub.
  - https://community.shopify.com/t/integracao-com-o-bling/147095 — lojista sem conseguir integrar.
- **Gambiarra atual:** digitar a nota à mão, contratar agência para integrar (serviço avulso) ou pagar hub de integração.

## Validação (Rui)

| Item | Achado |
|---|---|
| Concorrentes | App oficial do Bling (nota ~2); "Bling Processamento Automático", app de terceiro que só sincroniza rastreio; hubs (Integrai e outros) mais caros e amplos; agências que fazem a integração como serviço |
| **Canal orgânico** | ✅ **Validado.** Quem busca "Bling" na Shopify App Store encontra o app oficial mal avaliado e um app de terceiro que corrige só um pedaço. A existência e as avaliações desse app de remendo mostram que lojistas procuram e instalam soluções ali. https://apps.shopify.com/blingconnector |
| Cobrança automática | ✅ Assinatura pela própria Shopify (Billing API), cobrada na fatura do lojista |
| Lacuna | Nenhum conector completo e confiável, focado em Shopify + Bling, com preço de pequeno lojista |
| Veredito | `oportunidade`, nota 7,8 |

## Ata — "Ponte" (integração Shopify ↔ Bling que funciona)

**Acusação (Vera):**
1. O Bling pode consertar o próprio app a qualquer momento e matar o mercado.
2. Sincronizar estoque é crítico: se a Raspberry cair, o lojista vende o que não tem. O risco é de reputação.
3. Usar a marca "Bling" no nome do app pode violar as regras da loja e a marca de terceiros.
4. Tamanho do mercado desconhecido: quantos lojistas usam Shopify **e** Bling? (SUPOSIÇÃO)
5. A Shopify revisa o app antes de entrar na loja (exige webhooks de privacidade e qualidade). Pode levar semanas.

**Defesa (Caio):**
1. O app oficial está mal avaliado há anos (avaliação negativa desde 2023, e as de 2026 continuam). Não há sinal de prioridade.
2. O MVP começa com **pedidos → Bling e nota/rastreio → Shopify**. O estoque vem com margem de segurança e alerta,
   e um monitor externo avisa se a Pi cair. Com 20 lojas pagantes, muda para um servidor de R$ 30/mês.
3. Nome próprio ("Ponte"), com "integração com Bling" só na descrição, como fazem outros apps.
4. A loja de apps é o canal e o teste ao mesmo tempo: instalações orgânicas medem a demanda sem gastar com anúncio.

**Laudo pericial (Lúcia, testadora, como perita do lojista):** as reclamações são operacionais e diárias (nota,
preço, cancelamento). Quem tem essa dor procura solução toda semana. Disposição a pagar alta, porque o erro custa
nota fiscal digitada à mão e venda sem estoque.

### Sentença (Juíza Marta): **APROVADO_COM_CONDICOES · 7,8**
É a primeira ideia que cumpre a regra inteira: dor comprovada nas palavras dos lojistas, canal orgânico validado
(a loja de apps), cobrança automática pela própria Shopify e nenhum conector focado e confiável.

**Condições:**
1. Antes de programar, confirmar na documentação oficial da API v3 do Bling que apps de terceiros podem se
   integrar (OAuth, limites de requisição, webhooks).
2. MVP em 2 semanas, só com o essencial: pedido pago → Bling; nota fiscal e rastreio → Shopify; cancelamento → Bling.
   Estoque com margem de segurança.
3. **Teste sem anúncio:** app na loja com 14 dias grátis. Meta: 10 instalações orgânicas e 3 pagantes em 30 dias depois da aprovação. Se não bater, volta ao tribunal.
4. Nome próprio, sem a marca de terceiros no nome.
5. Monitor externo de disponibilidade e alerta. Plano de migração da Pi para servidor ao passar de 20 lojas.
