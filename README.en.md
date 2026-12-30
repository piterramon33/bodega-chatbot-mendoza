# RAG chatbot for Mendoza wineries 🍷

**[Versión en español](README.md)**

Demo chatbot for **Bodega Ejemplo Los Andes**, a fictional winery in Mendoza, Argentina. It answers
questions about wines, opening hours, tours and prices using only the documents in [`docs/`](docs/),
takes booking requests, and hands the conversation to a person when it cannot help. It runs on
**Telegram**, **WhatsApp Cloud API** and a **console simulator**. The bot speaks Rioplatense Spanish.

> Portfolio project. The winery, wines, prices, addresses and phone numbers are all made up.

<p align="center">
  <img src="assets/demo.gif" width="360" alt="Demo conversation: the Malbec price with its source, 'I don't have that' for Syrah, and a booking request left pending">
</p>

The replies in the animation are real output from the bot running on Gemini
([transcript](assets/demo_conversation.json)). To regenerate it, run
`python scripts\make_demo_gif.py --record` (needs keys), or drop `--record` to redraw it from the
saved transcript.

## What it does

| Behaviour | How |
|-|-|
| Answers **only from the documents** | RAG: retrieve the closest chunks; the LLM must cite `[n]` after every fact. An answer without a valid citation is discarded. |
| If the answer isn't there, **it says so and offers a person** | Two layers: no chunk above `MIN_SCORE` → no LLM call; the LLM replies `NO_SE` → nothing is invented. |
| **Never invents prices, stock or availability** | Explicit prompt rule; the documents say stock is confirmed at the shop. |
| **Understands follow-ups** ("¿y el Chardonnay?", "¿y cuánto dura?") | Before retrieval, the LLM rewrites the message using the previous question ("¿Cuánto sale el Chardonnay?"), see [`followup.py`](app/rag/followup.py). The answer is still built from the documents only. |
| **Bookings**: name, visit, date, party size, phone | A state machine with no LLM ([`booking.py`](app/bot/booking.py)). It validates each field, shows a summary, asks for confirmation and stores a **pending** request. The bot never confirms on its own: a person decides. The visits, their prices and their season are read from [`docs/`](docs/visitas_y_tarifas.md); it rejects Sundays, the holidays the winery closes on, and the harvest experience outside February to April. If the first message already gives the visit, the party size or the date ("reserva para 4 personas el 15/03"), it keeps them and doesn't ask again; if it also asks something ("¿qué precio tiene?"), it answers that from the docs first. It never promises availability: it says the team confirms it. |
| **Staff confirm or reject** | With `/confirmar N` or `/rechazar N` from the staff chat ([`admin.py`](app/bot/admin.py)). The customer reads it in the bot's next reply, or by asking "¿ya confirmaron mi reserva?". |
| **Hands off to a person** | When the user asks, after **2 unresolved answers in a row**, or for groups over 12. The handoff is logged and can alert a staff Telegram chat. |
| **Privacy** | User IDs are stored in SQLite as an HMAC-SHA256 keyed with a secret, never in clear text. With `DATA_KEY` set, everything the person writes is encrypted too. |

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

## With Google Gemini

Gemini exposes an OpenAI-compatible endpoint, so no code changes are needed: the `.env` is
enough. Get a key from [Google AI Studio](https://aistudio.google.com/apikey). This is the
configuration the bot was tested end to end with:

```ini
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_API_KEY=<your Google AI Studio key>
LLM_MODEL=gemini-3.5-flash-lite
LLM_REASONING_EFFORT=low
LLM_MAX_TOKENS=1024
LLM_FALLBACK_MODELS=gemini-flash-lite-latest,gemini-3.8-flash
EMBED_MODEL=gemini-embedding-2
MIN_SCORE=0.54
```

What the tests showed:

- **A light primary model.** `gemini-3.5-flash-lite` answered in about 2–3 s on a good
  connection. Larger models returned 503 (overloaded), 429 (out of quota) or were too slow.
- **Fallback models.** On 429, 500, 502, 503, 504, a timeout or a connection error, the bot
  tries the next model in `LLM_FALLBACK_MODELS`. Without fallbacks, those errors end in the
  "technical problem" message.
- **Low reasoning.** Gemini models think before answering, which uses up tokens. With
  `LLM_REASONING_EFFORT=low` and `LLM_MAX_TOKENS=1024` answers are not cut off.
- **`MIN_SCORE=0.54`.** With `gemini-embedding-2`, questions the documents answer scored 0.55–0.78
  and off-topic ones (the capital of France, the World Cup) 0.52–0.53. The margin is narrow: if
  you add documents, recalibrate with `scripts/search.py`.
- **Automatic re-indexing.** When `EMBED_MODEL`, the chunk settings or anything in `docs/`
  changes, the index is rebuilt on the next start: it stores a hash of what it indexed and
  compares it. If nothing changed, nothing is embedded again.

## Telegram

1. Create a bot with [@BotFather](https://t.me/BotFather) and put the token in `TELEGRAM_BOT_TOKEN`.
2. Choose a random `TELEGRAM_WEBHOOK_SECRET`.

**No tunnel** (long polling, quickest way to try it):

```powershell
python scripts\telegram_polling.py
```

If the network is down, at startup or later, it waits and retries every 5 seconds. If Telegram rejects
the token, it stops and says so. Run one copy at a time: Telegram does not allow two.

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
Set `ADMIN_CHAT_ID` to receive every handoff and booking request as a Telegram message, and to use the
staff commands from that chat: `/reservas` lists pending requests (`/reservas todas`, all of them),
`/confirmar 3 los esperamos 10:30` confirms #3 with an optional note for the customer, and `/rechazar 3`
rejects it. A decision can be corrected until the customer reads it. In a group, any member can use them.
With the webhook they also need `TELEGRAM_WEBHOOK_SECRET`; without it anyone could forge a staff message,
so they stay off.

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
automatically if the index is empty or `docs/` or the embedding model changed.

## Tests

```powershell
python -m pytest
```

They run offline, with no keys and no network, and cover four areas:

- retrieval cites the right document and section;
- out-of-scope questions get no answer;
- the booking flow, including every invalid-input case;
- a first message that already gives the party size, the date and a question, the price summary
  matching each visit's price, and re-indexing after `docs/` changes;
- staff commands: only the staff chat can use them, the customer is told once, and their ID is never stored;
- choosing the visit by number or name, its season, and closed days (Good Friday included);
- general price questions list every price: any the model skips is added from the docs;
- handoff rules, user-ID hashing, and webhook secret and signature checks;
- follow-ups: which messages count as one, rewriting with the previous question (also chained),
  memory expiry and reset, no sharing between users, and falling back to the raw question when
  the rewrite fails.

## Known limitations

- Short memory: only the last question is kept, for `FOLLOWUP_MINUTES` (30; `0` turns it off).
  Bot replies and booking data are never kept for this. Side questions during a booking are
  answered on their own, and offline mode has no memory (there is no LLM to rewrite).
- Rewriting is one more LLM call. It runs for follow-ups and for very short questions
  ("¿Hay wifi?") asked within a few minutes of a previous one, so those replies take 1–2 s longer.
- Intents are rule-based: they are predictable, but they don't cover every phrasing.
- `MIN_SCORE` depends on the embedding model. It was measured at `0.54` for `gemini-embedding-2`;
  the default `0.30` for `text-embedding-3-small` **has not been calibrated**. Use
  `scripts/search.py` to tune it.
- Names, phone numbers and messages are encrypted in SQLite (Fernet) only when `DATA_KEY` is set; see
  `.env.example` for the command that creates one. Without it they are stored in plain text, and rows written
  before the key stay that way. It protects a leaked database or backup, not a machine where `.env` can be
  read. Visit, date and group size are not encrypted, and there is no retention policy.
- Customers learn the decision the next time they write. Telling them earlier would mean storing their
  Telegram ID or WhatsApp number in clear text; staff have their phone number for anything urgent.
- `POST /chat` is off unless `CHAT_API_KEY` is set, and then requires it in the `X-API-Key` header. It is a
  single shared key, with no rate limit.

## License

[MIT](LICENSE).
