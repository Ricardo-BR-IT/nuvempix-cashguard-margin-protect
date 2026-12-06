# NuvemPix CashGuard & Margin Protect (NUVEMSHOP)

Automatiza o desconto progressivo via PIX na Nuvemshop recalculando a margem líquida em tempo real contra as taxas dos gateways de pagamento, bloqueando pedidos com prejuízo operacional e emitindo estornos automáticos de segurança via API webhooks.

- **Live Cloud Console & OAuth Install:** https://www.cronorio.com.br/platform-hub/apps/nuvemshop/nuvempix-cashguard-margin-protect
- **REST Execution Endpoint:** `https://www.cronorio.com.br/platform-hub/api/nuvemshop/nuvempix-cashguard-margin-protect/execute`
- **Webhook Receiver:** `https://www.cronorio.com.br/platform-hub/webhooks/nuvemshop/nuvempix-cashguard-margin-protect`
- **Commercial License (Stripe / PIX):** https://www.cronorio.com.br/venture-studio/apps/nuvempix-cashguard-margin-protect/checkout.php?plan=Pro&amount=79

## Run Tests Locally
```bash
pytest test_handler.py -v
```
