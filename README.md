# WhatsApp Voice Business Assistant

A backend-first starter for the assignment: a shopkeeper speaks to a WhatsApp Business number; the service transcribes the message, interprets a limited business action, updates a per-shop ledger, and replies by voice (with a text fallback).

It also includes a responsive admin dashboard for shop owners to review performance, catalog stock, transaction history, customer/supplier balances, and assistant setup. Open `http://127.0.0.1:8000` after starting the API. The connection screen can create a shop or connect an existing shop ID; a clearly marked preview mode lets you inspect the UI without credentials.

## What this version supports

- WhatsApp voice notes and text messages.
- OpenAI speech transcription and structured intent extraction. Model names are configurable in `.env`.
- Voice-driven product registration, sales, purchases, expenses, product stock queries, and today's recorded sales total.
- Credit sales and purchases, customer/supplier balance queries, and customer/supplier payments against recorded balances.
- Shop-specific product names and aliases, configurable units and default prices.
- Atomic stock-and-ledger writes, duplicate transaction protection, and refusal to sell more stock than is recorded.
- Immutable transaction reversals (via voice `reverse_last` or `POST /admin/shops/{shop_id}/entries/{entry_id}/reverse` and the dashboard) that restore stock and balances without editing history.
- Durable database-backed inbound message queue (`inbound_jobs`) with automatic retries and startup recovery.
- Versioned schema migrations (`migrations.py`) applied automatically on startup or via `python migrations.py upgrade`.
- Operational monitoring via `GET /health` (database + queue status) and `GET /admin/metrics`.
- Language-specific extraction quality gate (`evals/quality_gate.py`) covering English, Urdu, Roman Urdu, Punjabi, Hindi, Pashto, Sindhi, Saraiki, and Balochi.
- Clarification when required details are missing or a product is not registered.
- Voice responses when text-to-speech and WhatsApp credentials are configured; otherwise, a text response.
- Protected API endpoints for shop and product setup and for reviewing the ledger.

## Run locally (Windows PowerShell)

1. Install Python 3.11 or later.
2. In this folder, create and activate a virtual environment:

   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env` and fill in the keys. Set `ADMIN_TOKEN` to a long random secret, then set the Meta WhatsApp credentials, supported Graph API version, webhook verification token, app secret, and OpenAI API key.
4. Start the API:

   ```powershell
   uvicorn main:app --reload --host 127.0.0.1 --port 8000
   ```

5. Open `http://127.0.0.1:8000`, enter the admin key from `.env`, and create or connect your shop. Add products in the dashboard, then register the shopkeeper's WhatsApp number in Meta so incoming voice and text messages can be processed.

6. Expose the local endpoint over HTTPS with a tunnel during development, then configure the Meta webhook callback URL as `https://<your-host>/webhook`. Use the same `WHATSAPP_VERIFY_TOKEN` in Meta and subscribe to WhatsApp message events. The API version setting must be a currently supported Graph API version for the WhatsApp app.
7. Register a shop or add catalog items through the dashboard. Example PowerShell requests for administrators who prefer the API:

   ```powershell
   $headers = @{ "X-Admin-Token" = "YOUR_ADMIN_TOKEN" }
   $shop = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/admin/shops `
     -Headers $headers -ContentType 'application/json' `
     -Body '{"name":"Corner Shop","owner_wa_id":"923001234567","language":"auto"}'

   Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/admin/shops/$($shop.id)/products" `
     -Headers $headers -ContentType 'application/json' `
     -Body '{"name":"Sugar","aliases":["cheeni","chini"],"unit":"kg","opening_stock":50,"sale_price":180,"purchase_price":150}'
   ```

The `owner_wa_id` must match the sender ID Meta puts in inbound messages, normally digits without a plus sign. Keep the admin endpoints private; the token is a simple bootstrap control, not a substitute for production identity management.

## Configuration

| Variable | Purpose |
| --- | --- |
| `OPENAI_API_KEY` | Enables transcription, intent parsing, translation, and voice replies |
| `OPENAI_TRANSCRIPTION_MODEL` | Speech-to-text model; defaults to `gpt-4o-mini-transcribe` |
| `OPENAI_INTERPRETATION_MODEL` | Structured intent and translation model |
| `OPENAI_TTS_MODEL`, `OPENAI_TTS_VOICE` | Optional spoken responses |
| `WHATSAPP_ACCESS_TOKEN` | Meta Cloud API token |
| `WHATSAPP_PHONE_NUMBER_ID` | WhatsApp Business phone number ID |
| `WHATSAPP_API_VERSION` | Supported Graph API version, e.g. `vNN.0` from the Meta app setup |
| `WHATSAPP_VERIFY_TOKEN` | Secret used for webhook verification handshake |
| `WHATSAPP_APP_SECRET` | Validates inbound webhook signatures |
| `ADMIN_TOKEN` | Protects shop and product management endpoints |
| `DATABASE_URL` | Defaults to local SQLite; set a PostgreSQL URL for deployment |
| `APP_ENV` | Set to `production` to require a webhook app secret |

## Important product safeguards and next steps

- Evaluate transcription and transaction extraction separately for every advertised language and local accent. Do not infer support from the model name; use native-speaker voice samples and measure errors.
- Keep API keys in a secret manager in production. Use HTTPS, a restricted network path for admin routes, per-shop access controls, backups, retention limits, and a documented audio deletion policy.
- Replace `BackgroundTasks` with a durable queue for production. A process restart can interrupt a task after the webhook has been acknowledged.
- Add Alembic migrations before changing deployed database schemas. `create_all` here only creates missing tables; it does not migrate existing ones.
- Add customer/supplier accounts and credit balances as a separate, explicitly tested ledger feature before recording credit transactions.
- Implement correction as reversal plus replacement; never silently edit financial history.
- Use PostgreSQL in deployment. SQLite is for local setup only.

## API

- `GET /health` (DB + queue health)
- `GET /admin/metrics` (queue and ledger counts)
- `GET /webhook` and `POST /webhook` (Meta verification and durable inbound queueing)
- `POST /admin/shops` (create a shop)
- `POST /admin/shops/{shop_id}/products` (add a catalog product)
- `GET /admin/shops/{shop_id}/products`
- `GET /admin/shops/{shop_id}/entries`
- `POST /admin/shops/{shop_id}/entries/{entry_id}/reverse` (reverse a transaction)
- `GET /admin/shops/{shop_id}/balances`
- `GET /admin/shops/{shop_id}/summary`

All `/admin` requests require `X-Admin-Token`. API docs are at `/docs` while the server is running.

## Run automated checks

```powershell
python -m unittest discover -s tests -v
```

The tests use an isolated in-memory SQLite database and mock speech interpretation, so they do not contact WhatsApp or OpenAI. They cover sales, purchases, credit balances, payment guards, clarifications, duplicate message protection, dashboard APIs, and frontend assets.
