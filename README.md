# Chatbot RAG para bodegas de Mendoza 🍷

**[English version](README.en.md)**

Chatbot de demo para **Bodega Ejemplo Los Andes**, una bodega ficticia de Mendoza. Responde sobre
vinos, horarios, visitas y tarifas usando solo los documentos de [`docs/`](docs/), toma solicitudes
de reserva y deriva a una persona cuando no puede ayudar. Funciona por **Telegram**, por
**WhatsApp Cloud API** y por un **simulador de consola**.

> Proyecto de portfolio. La bodega, los vinos, los precios, las direcciones y los teléfonos son inventados.

<p align="center">
  <img src="assets/demo.gif" width="360" alt="Conversación de demo: precio del Malbec con su fuente, «no lo tengo» para el Syrah y una solicitud de reserva que queda pendiente">
</p>

Las respuestas de la animación son reales: salen del bot con Gemini ([transcripción](assets/demo_conversation.json)).
Para regenerarla: `python scripts\make_demo_gif.py --record` (con claves) o sin `--record` para
redibujarla desde la transcripción guardada.

## Qué hace

| Comportamiento | Cómo está resuelto |
|-|-|
| Responde **solo con los documentos** | RAG: busca los fragmentos más parecidos, el LLM tiene que citar `[n]` cada dato. Una respuesta sin cita válida se descarta. |
| Si no está, **lo dice y ofrece una persona** | Dos capas: si ningún fragmento supera `MIN_SCORE` no se llama al LLM; si el LLM responde `NO_SE`, tampoco se inventa nada. |
| **No inventa precios, stock ni disponibilidad** | Regla explícita en el prompt + los documentos dicen que el stock se confirma en la tienda. |
| **Entiende seguimientos** («¿y el Chardonnay?», «¿y cuánto dura?») | Antes de buscar, el LLM reescribe la pregunta con la anterior («¿Cuánto sale el Chardonnay?») ([`followup.py`](app/rag/followup.py)). La respuesta se sigue armando solo con los documentos. |
| **Reservas**: nombre, visita, fecha, personas, teléfono | Máquina de estados sin LLM ([`booking.py`](app/bot/booking.py)): valida cada dato, resume, pide confirmación y guarda una solicitud `pendiente`. El bot nunca confirma por su cuenta: lo decide una persona. Las visitas, sus precios y su temporada se leen de [`docs/`](docs/visitas_y_tarifas.md); no toma domingos, feriados con la bodega cerrada ni la vendimia fuera de febrero a abril. Si el primer mensaje ya trae la visita, la cantidad de personas o la fecha («reserva para 4 personas el 15/03»), las anota y no las vuelve a pedir; si además pregunta algo («¿qué precio tiene?»), primero lo responde desde los documentos. La disponibilidad no la promete: avisa que la confirma el equipo. |
| **El equipo confirma o rechaza** | Con `/confirmar N` o `/rechazar N` desde el chat del equipo ([`admin.py`](app/bot/admin.py)). El cliente lo lee en la próxima respuesta del bot, o si pregunta «¿ya confirmaron mi reserva?». |
| **Deriva a una persona** | Cuando el usuario lo pide, después de **2 respuestas seguidas sin resolver**, o con grupos de más de 12 personas. Queda registrada y, opcionalmente, avisa a un chat de Telegram del equipo. |
| Tono **rioplatense y corto** | Prompt + mensajes fijos en [`prompts.py`](app/bot/prompts.py). |
| **Privacidad** | En SQLite el ID de usuario se guarda como HMAC-SHA256 con una clave secreta, nunca en claro. Con `DATA_KEY`, también se cifra todo lo que escribe la persona. |

## Arquitectura

```
Telegram ─┐                                    ┌─ intents (reglas)
WhatsApp ─┼─> canal (parse/send) ─> Engine ────┼─ reserva (máquina de estados) ─> SQLite
Consola ──┘   intercambiable                   └─ RAG: embeddings API ─> Chroma ─> LLM con citas
```

- `app/channels/`: cada canal implementa `parse(payload)` y `send(chat_id, text)`. El motor no sabe
  de qué canal viene el mensaje; sumar uno nuevo es escribir una clase más.
- `app/bot/engine.py`: decide si el mensaje es saludo, pedido de persona, paso de reserva o consulta.
- `app/rag/`: ingesta, chunking y recuperación adaptados de
  [rag-over-your-docs](https://github.com/piterramon33/rag-over-your-docs). Cambios principales:
  - **chunks por título `##`**: cada vino queda junto a su precio y cada cita apunta a una sección;
  - **embeddings por API** compatible con OpenAI (antes era un modelo local);
  - **todo en español**: prompt, normalización de acentos y modo offline.
- `app/storage/db.py`: conversaciones, mensajes, solicitudes de reserva y derivaciones.

## Inicio rápido (Windows / PowerShell)

Requiere Python 3.11 o superior. Si la carpeta está dentro de OneDrive, creá el entorno virtual
fuera de ella (por ejemplo `py -3.13 -m venv $HOME\.venvs\bodega`): la sincronización lo traba.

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

**Sin claves** (modo offline: buscador léxico y respuestas copiadas del documento, sin LLM):

```powershell
python scripts\chat.py --offline
```

**Con claves**: completá `LLM_API_KEY` en `.env` (por defecto usa OpenAI: `gpt-4o-mini` y
`text-embedding-3-small`; sirve cualquier endpoint compatible, con URL y clave separadas para
embeddings si querés) y corré:

```powershell
python scripts\ingest.py
```
```powershell
python scripts\chat.py
```

En el simulador hacés de cliente y de equipo: `/reservas` lista las solicitudes pendientes, `/confirmar 1` y
`/rechazar 1` las responden, `/derivaciones` lista las derivaciones y `/salir` sale.

## Con Google Gemini

Gemini tiene un endpoint compatible con OpenAI, así que no hace falta tocar código: alcanza con
el `.env`. La clave se saca en [Google AI Studio](https://aistudio.google.com/apikey). Esta es la
configuración con la que se probó el bot de punta a punta:

```ini
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_API_KEY=<tu clave de Google AI Studio>
LLM_MODEL=gemini-3.5-flash-lite
LLM_REASONING_EFFORT=low
LLM_MAX_TOKENS=1024
LLM_FALLBACK_MODELS=gemini-flash-lite-latest,gemini-3.8-flash
EMBED_MODEL=gemini-embedding-2
MIN_SCORE=0.54
```

Lo que se aprendió en las pruebas:

- **Modelo principal liviano.** `gemini-3.5-flash-lite` respondió en unos 2–3 s con buena
  conexión. Los modelos más grandes devolvían 503 (saturados), 429 (sin cuota) o tardaban
  demasiado.
- **Modelos de respaldo.** Si el principal da 429, 500, 502, 503, 504, timeout o error de
  conexión, el bot prueba el siguiente de `LLM_FALLBACK_MODELS`. Sin respaldo, esos errores
  terminan en el mensaje de «problema técnico».
- **Razonamiento bajo.** Los modelos de Gemini «piensan» antes de responder y eso consume
  tokens. Con `LLM_REASONING_EFFORT=low` y `LLM_MAX_TOKENS=1024` la respuesta no se corta.
- **`MIN_SCORE=0.54`.** Con `gemini-embedding-2`, las preguntas que los documentos responden
  sacaron entre 0.55 y 0.78; las que no (capital de Francia, el mundial), entre 0.52 y 0.53. El
  margen es chico: si agregás documentos, volvé a calibrar (ver más abajo).
- **Reindexado automático.** Si cambiás `EMBED_MODEL`, el tamaño de los chunks o el contenido de
  `docs/`, el índice se rearma solo en el próximo arranque: guarda una huella (hash) de lo que
  indexó y la compara. Si nada cambió, no se vuelve a pagar el embedding.

## Telegram

1. Hablale a [@BotFather](https://t.me/BotFather), creá un bot con `/newbot` y copiá el token en `TELEGRAM_BOT_TOKEN`.
2. Inventá un texto aleatorio para `TELEGRAM_WEBHOOK_SECRET` (letras, números, `_` y `-`).

**Opción A, sin túnel (la más rápida para probar)**, con long polling:

```powershell
python scripts\telegram_polling.py
```

Si no hay internet, al arrancar o después, espera y reintenta cada 5 segundos. Si Telegram rechaza el
token, se detiene y lo avisa. Corré una sola copia a la vez: Telegram no admite dos.

**Opción B, webhook con túnel** (como funcionaría en producción). En una terminal levantá la API:

```powershell
uvicorn app.main:app --port 8000
```

En otra, el túnel. Con **cloudflared** no hace falta cuenta:

```powershell
winget install --id Cloudflare.cloudflared
```
```powershell
cloudflared tunnel --url http://localhost:8000
```

Copiá la URL `https://<algo>.trycloudflare.com` que imprime y registrala en Telegram:

```powershell
python scripts\set_webhook.py https://<algo>.trycloudflare.com
```

Telegram va a mandar cada mensaje a `/webhook/telegram` con el header
`X-Telegram-Bot-Api-Secret-Token`; si no coincide con tu secreto, la API responde 401.
`python scripts\set_webhook.py --info` muestra el estado y `--delete` lo borra.

Alternativa con **ngrok** (pide cuenta gratuita): `ngrok http 8000` y usás la URL `https://...ngrok-free.app` igual que arriba.
La URL del túnel cambia cada vez que lo reiniciás: volvé a correr `set_webhook.py`.

**Chat del equipo**: poné en `ADMIN_CHAT_ID` el ID de tu chat (escribile al bot y miralo en
`https://api.telegram.org/bot<TOKEN>/getUpdates`) y cada derivación y cada solicitud de reserva te llega como mensaje. Sin
`ADMIN_CHAT_ID`, los avisos quedan en el log y nadie puede usar los comandos del equipo:

| Comando | Qué hace |
|-|-|
| `/reservas` | Lista las pendientes con nombre y teléfono (`/reservas todas`: también las respondidas) |
| `/confirmar 3 los esperamos 10:30` | Confirma la #3; el mensaje para el cliente es opcional |
| `/rechazar 3 ese día no hay lugar` | La rechaza |

Una decisión se puede corregir hasta que el cliente la lee. Si el chat es un grupo, cualquiera de sus
miembros puede usar los comandos. Con webhook hace falta además `TELEGRAM_WEBHOOK_SECRET`: sin él,
cualquiera podría simular un mensaje del equipo, así que quedan apagados.

## WhatsApp Cloud API

La capa está implementada y testeada con payloads de ejemplo de Meta, **pero no se probó contra
una cuenta real** (requiere una app de Meta y un número de WhatsApp Business).

1. En [developers.facebook.com](https://developers.facebook.com/) creá una app tipo *Business* y agregá el producto **WhatsApp**.
2. Copiá el *token de acceso* a `WHATSAPP_TOKEN`, el *Phone number ID* a `WHATSAPP_PHONE_NUMBER_ID`
   y el *App secret* (Configuración de la app → Básica) a `WHATSAPP_APP_SECRET`.
3. Inventá un `WHATSAPP_VERIFY_TOKEN`.
4. Con la API y el túnel corriendo, en WhatsApp → Configuración → Webhook poné
   `https://<tu-túnel>/webhook/whatsapp` y el mismo verify token, y suscribite al campo `messages`.

La API responde el desafío `hub.challenge` en el `GET` y verifica la firma `X-Hub-Signature-256`
de cada `POST` con el app secret.

## Docker

```powershell
docker compose up --build
```

Con túnel incluido (la URL aparece en los logs del servicio `tunnel`):

```powershell
docker compose --profile tunnel up --build
```

La base SQLite y el índice viven en el volumen `bot-data`. Al arrancar, si el índice está vacío
o cambiaron `docs/` o el modelo de embeddings, se indexa `docs/` automáticamente.

## Endpoints

| Método | Ruta | Para qué |
|-|-|-|
| GET | `/health` | Estado y canales configurados |
| POST | `/chat` | `{"user_id": "...", "text": "..."}` → respuesta JSON, sin canal. Pide la clave `CHAT_API_KEY` en el header `X-API-Key`; sin clave en `.env`, está apagado (404) |
| POST | `/webhook/telegram` | Updates de Telegram (verifica el secret token) |
| GET/POST | `/webhook/whatsapp` | Verificación y mensajes de WhatsApp (verifica la firma) |

Para probar `/chat`, poné una clave en `CHAT_API_KEY`, levantá la API y mandale un mensaje:

```powershell
Invoke-RestMethod http://localhost:8000/chat -Method Post -Headers @{"X-API-Key"="tu-clave"} -ContentType "application/json" -Body '{"user_id": "demo", "text": "hola"}'
```

## Datos y privacidad

- Tablas: `conversations`, `messages`, `booking_requests` (`pendiente`, `confirmada` o `rechazada`) y `handoffs`.
- Para entender seguimientos, `conversations` guarda **solo la última pregunta** durante
  `FOLLOWUP_MINUTES` (30 por defecto; `0` la apaga). Nunca guarda ahí las respuestas del bot ni
  los datos de la reserva, y un saludo, una derivación o una reserva la borran.
- El ID de Telegram o el número de WhatsApp se guarda como `HMAC-SHA256(USER_ID_SECRET, "canal:id")`.
  Un SHA-256 simple se podría revertir probando todos los IDs posibles; con la clave secreta, no.
  Cambiá `USER_ID_SECRET` en `.env`.
- **Cifrado**: con una clave en `DATA_KEY` se cifra (Fernet) todo lo que escribe la persona: nombre y teléfono
  de la reserva, mensajes, conversación en curso, derivaciones y notas del equipo
  ([`sealing.py`](app/storage/sealing.py)). Creá la clave y copiala en `.env`:

  ```powershell
  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  ```

  - Sin clave se guarda en texto plano y el bot lo avisa al arrancar.
  - Si perdés la clave, esos datos no se recuperan. Lo guardado antes de ponerla sigue en texto plano.
  - Protege si se filtra la base o un backup, no si alguien accede a la PC, donde también está `.env`.
  - Fecha, visita y cantidad de personas quedan sin cifrar.
- **Límite de la demo**: no hay plazo de borrado; con datos reales habría que definirlo.

## Tests

```powershell
python -m pytest
```

Corren sin claves ni red (embedder por hash y selector de frases):

- [`test_retrieval.py`](tests/test_retrieval.py): para cada pregunta, el primer resultado y la
  respuesta citan **el documento y la sección correctos**. Las preguntas fuera de tema no se
  responden, y una respuesta sin cita válida se descarta.
- [`test_booking.py`](tests/test_booking.py): el flujo completo guarda una solicitud `pendiente`.
  También cubre fechas inválidas, pasadas, con menos de 48 h o en domingo, la cancelación a mitad
  del flujo, las preguntas en el medio de la reserva y los grupos grandes.
- [`test_booking_prefill.py`](tests/test_booking_prefill.py): el primer mensaje con personas,
  fecha y una pregunta («reserva para 4, ¿qué precio tiene?»), que el resumen de tarifas coincida
  con el precio de cada visita y que el índice se rearme al editar `docs/`.
- [`test_admin.py`](tests/test_admin.py): solo el chat del equipo puede confirmar o rechazar, el cliente se
  entera una sola vez y su ID nunca se guarda.
- [`test_visits.py`](tests/test_visits.py): la visita se elige por número o nombre, la vendimia solo en
  temporada, y los días que la bodega cierra (también Viernes Santo) se rechazan.
- [`test_prices.py`](tests/test_prices.py): si piden los precios en general y el modelo se saltea
  alguno, el código lo agrega desde los documentos.
- [`test_handoff_and_privacy.py`](tests/test_handoff_and_privacy.py): derivación por pedido y tras
  2 respuestas sin resolver, y que el ID crudo nunca llegue a la base.
- [`test_followups.py`](tests/test_followups.py): qué mensajes cuentan como seguimiento, que se
  reescriban con la pregunta anterior (y en cadena), que la memoria venza, se borre con un saludo,
  una derivación o una reserva, no se mezcle entre usuarios, y que si la reescritura falla se use
  la pregunta tal cual.
- [`test_channels.py`](tests/test_channels.py): webhooks de Telegram y WhatsApp, con secreto y
  firma correctos e incorrectos.
- [`test_api_and_guards.py`](tests/test_api_and_guards.py): el camino con API se ejerce con el SDK
  real de OpenAI y HTTP simulado, comprobando el endpoint, el prompt y que las citas se parseen.
  También verifica que un vino que no está en el catálogo no reciba un precio ajeno y que una caída
  de la API igual devuelva una respuesta.

## Calibrar `MIN_SCORE`

El umbral depende del modelo de embeddings. Para `gemini-embedding-2` se midió `0.54` (ver la
sección de Gemini). `0.30` es solo un punto de partida para `text-embedding-3-small` y **no se
calibró con claves reales**. Probá preguntas que los documentos sí responden y otras que no, y
elegí un valor entre los dos grupos:

```powershell
python scripts\search.py "¿Cuánto sale el Malbec Reserva?"
```

## Estructura

```
app/
  config.py            settings desde .env
  main.py              FastAPI: /health, /chat, webhooks
  services.py          arma motor y canales
  rag/                 load, chunk, embed, index, answer, retriever, followup
  bot/                 engine, intents, booking, prompts
  channels/            base, telegram, whatsapp, console
  storage/db.py        SQLite
docs/                  base de conocimiento ficticia (5 archivos .md)
scripts/               chat, ingest, search, set_webhook, telegram_polling, make_demo_gif
assets/                demo.gif y su transcripción
tests/
```

## Limitaciones conocidas

- La memoria es corta: solo la última pregunta. Las preguntas que se hacen en medio de una reserva
  se responden solas, y en modo offline no hay memoria (no hay LLM que reescriba).
- Reescribir es una llamada más al LLM, y se hace con los seguimientos y con las preguntas muy
  cortas («¿Hay wifi?») cuando hubo una pregunta en los últimos minutos: esas respuestas tardan
  1–2 s más.
- Las intenciones (reservar, hablar con una persona, sí/no) se detectan con reglas: son
  predecibles, pero no entienden cualquier forma de decirlo.
- El modo offline es léxico: sirve para tests y demos, no para producción.
- `/chat` usa una sola clave compartida y no limita la cantidad de pedidos.
- El cliente se entera de la decisión cuando vuelve a escribir. Avisarle antes obligaría a guardar su ID de
  Telegram o su número de WhatsApp en claro; si es urgente, el equipo tiene su teléfono.

## Licencia

[MIT](LICENSE). La ingesta y la recuperación vienen de
[rag-over-your-docs](https://github.com/piterramon33/rag-over-your-docs), del mismo autor.
