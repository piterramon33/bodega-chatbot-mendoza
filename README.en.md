# RAG chatbot for Mendoza wineries 🍷

**[Versión en español](README.md)**

Demo chatbot for **Bodega Ejemplo Los Andes**, a fictional winery in Mendoza, Argentina. It answers
questions about wines, opening hours, tours and prices using only the documents in [`docs/`](docs/),
takes booking requests, and hands the conversation to a person when it cannot help. It runs on
**Telegram**, **WhatsApp Cloud API** and a **console simulator**. The bot speaks Rioplatense Spanish.

> Portfolio project. The winery, wines, prices, addresses and phone numbers are all made up.

## What it does

| Behaviour | How |
|-|-|
| Answers **only from the documents** | RAG: retrieve the closest chunks; the LLM must cite `[n]` after every fact. An answer without a valid citation is discarded. |
| If the answer isn't there, **it says so and offers a person** | Two layers: no chunk above `MIN_SCORE` → no LLM call; the LLM replies `NO_SE` → nothing is invented. |
| **Never invents prices, stock or availability** | Explicit prompt rule; the documents say stock is confirmed at the shop. |
| **Bookings**: name, date, party size, phone | A state machine with no LLM ([`booking.py`](app/bot/booking.py)). It validates each field, shows a summary, asks for confirmation and stores a **pending** request. It never confirms a booking. |
| **Hands off to a person** | When the user asks, after **2 unresolved answers in a row**, or for groups over 12. The handoff is logged and can alert a staff Telegram chat. |
| **Privacy** | User IDs are stored in SQLite as an HMAC-SHA256 keyed with a secret, never in clear text. |

## Architecture

```
Telegram ─┐                                    ┌─ intents (rules)
WhatsApp ─┼─> channel (parse/send) ─> Engine ──┼─ booking (state machine) ─> SQLite
Console ──┘   swappable                        └─ RAG: API embeddings ─> Chroma ─> LLM with citations
```

Ingestion, chunking and retrieval are adapted from
[rag-over-your-docs](https://github.com/piterramon33/rag-over-your-docs). The main changes:

- **heading-based chunks**: each wine stays together with its price, and every citation points to one section;
- **embeddings through an OpenAI-compatible API**, instead of a local model;
- **Spanish throughout**: prompt, accent normalization and offline mode.

## Quick start (Windows / PowerShell)

```powershell
py -3.13 -m venv .venv
```
```powershell
.\.venv\Scripts\Activate.ps1
```
```powershell
pip install -r requirements-dev.txt
```
```powershell
Copy-Item .env.example .env
```

Without API keys (lexical retrieval, answers copied from the docs, no LLM):

```powershell
python scripts\chat.py --offline
```

With keys: set `LLM_API_KEY` in `.env`. The defaults are OpenAI `gpt-4o-mini` and
`text-embedding-3-small`, and any OpenAI-compatible endpoint works, with an optional separate
URL and key for embeddings. Then run:

```powershell
python scripts\ingest.py
```
```powershell
python scripts\chat.py
```

## Telegram

1. Create a bot with [@BotFather](https://t.me/BotFather) and put the token in `TELEGRAM_BOT_TOKEN`.
2. Choose a random `TELEGRAM_WEBHOOK_SECRET`.

**No tunnel** (long polling, quickest way to try it):

```powershell
python scripts\telegram_polling.py
```

**Webhook + tunnel**. Start the API, then open the tunnel. cloudflared needs no account; ngrok works too, with `ngrok http 8000`:

```powershell
uvicorn app.main:app --port 8000
```
```powershell
cloudflared tunnel --url http://localhost:8000
```
```powershell
python scripts\set_webhook.py https://<something>.trycloudflare.com
```

The webhook rejects requests whose `X-Telegram-Bot-Api-Secret-Token` header does not match (HTTP 401).
Set `ADMIN_CHAT_ID` to receive every handoff as a Telegram message.

## WhatsApp Cloud API

The adapter is implemented and unit-tested against Meta's documented payloads, **but it has not
been tested against a live Meta app**. Create a Business app with the WhatsApp product, then fill
`WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET` and a `WHATSAPP_VERIFY_TOKEN`.
Point the webhook to `https://<tunnel>/webhook/whatsapp` and subscribe to `messages`. The API
answers the `hub.challenge` handshake and checks the `X-Hub-Signature-256` signature of each POST.

## Docker

```powershell
docker compose up --build
```
```powershell
docker compose --profile tunnel up --build
```

SQLite and the vector index live in the `bot-data` volume. On startup, `docs/` is indexed
automatically if the index is empty or the embedding model changed.

## Tests

```powershell
python -m pytest
```

They run offline, with no keys and no network, and cover four areas:

- retrieval cites the right document and section;
- out-of-scope questions get no answer;
- the booking flow, including every invalid-input case;
- handoff rules, user-ID hashing, and webhook secret and signature checks.

## Known limitations

- Single-turn RAG: follow-ups like "and the 2020 one?" are not resolved from history.
- Intents are rule-based: they are predictable, but they don't cover every phrasing.
- `MIN_SCORE=0.30` is a starting point that **has not been calibrated with real embeddings**. Use `scripts/search.py` to tune it.
- Booking requests store a name and phone number in plain text. That is fine for fictional data;
  real data would need encrypted columns and a retention policy.
- `/chat` is unauthenticated; disable or protect it in a real deployment.

## License

[MIT](LICENSE).
