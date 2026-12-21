# Ponte · Shopify ↔ Bling que funciona

App para a **Shopify App Store**. O lojista encontra o Ponte buscando "Bling" na loja de apps e paga pela própria
fatura da Shopify. Nada de anúncio e nada de vendedor.

**O que faz:**
| Shopify → Bling | Bling → Shopify |
|---|---|
| Pedido pago vira pedido de venda no Bling (cliente com CPF/CNPJ do checkout, itens, frete e desconto) | A nota fiscal autorizada fica gravada no pedido (número, chave e link do DANFE) + etiqueta "NF-e emitida" |
| Pedido cancelado muda para "Cancelado" no Bling | O rastreio marca o pedido como enviado e avisa o cliente |
| | O estoque do Bling vai para a Shopify **menos uma margem de segurança** |

**Resposta direta às reclamações do app oficial:** diário em português do que aconteceu com cada pedido, erros com
motivo e botão "Tentar de novo", reenvio automático quando o Bling cai, proteção contra pedido duplicado e
cancelamento sincronizado.

Python 3.9+ **só com a biblioteca padrão** + SQLite. Roda numa Raspberry Pi 4.

## Testes
```bash
python3 -m unittest discover -s tests -v    # 19 testes com Shopify e Bling simulados
```

## Colocar no ar (passos humanos, ~1 hora)

1. **Endereço público com HTTPS** (Cloudflare Tunnel, grátis):
   ```bash
   cloudflared tunnel create ponte
   cloudflared tunnel route dns ponte ponte.seudominio.com.br
   cloudflared tunnel run --url http://127.0.0.1:8095 ponte
   ```
2. **App na Shopify:** crie uma conta grátis em partners.shopify.com, depois *Apps → Criar app → manualmente*.
   - App URL: `https://ponte.seudominio.com.br/`
   - Redirect URL: `https://ponte.seudominio.com.br/auth/callback`
   - Webhooks de privacidade (obrigatórios): use `shopify.app.toml` ou configure as 3 URLs `…/webhooks`.
   - Copie a *Client ID* e o *Client secret*.
3. **App no Bling:** em *Central de Extensões → Área do integrador → Criar aplicativo* (tipo público).
   - Link de redirecionamento: `https://ponte.seudominio.com.br/bling/callback`
   - Escopos: pedidos de venda, contatos, produtos, estoques, notas fiscais e situações.
   - Copie o *Client ID* e o *Client Secret*. **Confira no portal developer.bling.com.br** os limites de chamada e ajuste `BLING_REQ_POR_SEG`.
4. **Instalar na Pi:**
   ```bash
   bash deploy/instalar_pi.sh https://ponte.seudominio.com.br
   ```
5. **Primeiro teste real:** crie uma *loja de desenvolvimento* no Partner Dashboard, instale o Ponte, conecte um Bling
   de teste e faça um pedido. Confira no Bling se cliente, itens, frete e desconto chegaram certos.
   O mapeamento fica todo em `ponte/mapeamento.py` (ajuste ali se o Bling pedir outro formato).
6. **Enviar para revisão da Shopify** com o texto de `docs/FICHA_APP_STORE.md`. Só depois da aprovação mude
   `PONTE_COBRANCA_TESTE=0` (cobrança real).

## Variáveis (`/etc/ponte.env`)
| Variável | Para quê |
|---|---|
| `SHOPIFY_API_KEY`, `SHOPIFY_API_SECRET` | credenciais do app na Shopify |
| `BLING_CLIENT_ID`, `BLING_CLIENT_SECRET` | credenciais do app no Bling |
| `PONTE_URL` | endereço público (https) |
| `PONTE_PLANO_PRECO` (9.90), `PONTE_TESTE_DIAS` (14) | preço em US$ e dias grátis |
| `PONTE_COBRANCA_TESTE` | `1` enquanto testa; `0` em produção |
| `BLING_REQ_POR_SEG` (2) | limite de chamadas ao Bling por loja |
| `PONTE_SITUACAO_CANCELADO` (12) | id da situação "Cancelado" no Bling |

## Segurança e LGPD
- Verificação HMAC em instalação, abertura e webhooks; session token (JWT) em toda chamada da tela.
- Só domínios `*.myshopify.com` são aceitos (sem SSRF); OAuth com `state` de uso único e validade de 10 min.
- O pedido completo (com dados do cliente) é apagado da fila assim que chega ao Bling.
- Webhooks `customers/redact`, `shop/redact` e `app/uninstalled` apagam dados; o banco tem permissão 600.
- ⚠ Tokens das lojas ficam no SQLite da Pi: proteja o cartão SD, faça backup criptografado e restrinja o SSH.

## Quando crescer
Com 20 lojas pagantes, mova para um servidor (cerca de R$ 30/mês) e configure um monitor externo em `/saude`
(ex.: UptimeRobot grátis). Se a Pi cair por pouco tempo, a Shopify reenvia os avisos de pedido por algumas horas e a fila retoma sozinha.
Uma queda longa pode perder avisos, por isso o monitor externo é obrigatório.
