"""FastAPI app: webhooks for Telegram and WhatsApp plus a small JSON chat endpoint.

Run:  uvicorn app.main:app --reload
"""
from __future__ import annotations

import hmac
import logging
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.bot import admin
from app.config import get_settings
from app.services import build_engine, build_notifier, build_telegram, build_whatsapp

log = logging.getLogger("bodega")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


class ChatIn(BaseModel):
    user_id: str = Field(min_length=1, max_length=100)
    text: str = Field(max_length=2000)


def create_app(settings=None, engine=None, telegram=None, whatsapp=None) -> FastAPI:
    """Factory. Tests inject a fake engine and channels; production builds them from .env."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        tg = telegram if telegram is not None else build_telegram(settings)
        wa = whatsapp if whatsapp is not None else build_whatsapp(settings)
        eng = engine or await run_in_threadpool(build_engine, settings, build_notifier(settings, tg))
        app.state.engine, app.state.telegram, app.state.whatsapp = eng, tg, wa
        if settings.admin_chat_id and tg and not tg.webhook_secret:
            log.warning("staff commands are off: set TELEGRAM_WEBHOOK_SECRET to use them with the webhook")
        log.info("channels: telegram=%s whatsapp=%s", bool(tg), bool(wa))
        yield

    app = FastAPI(title="Bodega Ejemplo Los Andes · chatbot", version="0.1.0", lifespan=lifespan)

    def answer_staff(channel, msg) -> str | None:
        # without a webhook secret anyone could forge an update from the staff chat
        if not getattr(channel, "webhook_secret", "") or not admin.from_staff(msg, settings.admin_chat_id):
            return None
        return admin.handle(app.state.engine.store, msg.text)

    async def process(channel, msg) -> None:
        engine, reply = app.state.engine, None
        text = await run_in_threadpool(answer_staff, channel, msg)
        if text is None:
            reply = await run_in_threadpool(engine.handle, msg.channel, msg.user_id, msg.text)
            text = reply.text
        try:
            await channel.send(msg.chat_id, text)
        except Exception:
            log.exception("could not send the reply on %s", channel.name)
            return
        if reply:
            await run_in_threadpool(engine.delivered, reply)

    @app.get("/health")
    def health():
        return {"status": "ok", "telegram": bool(app.state.telegram), "whatsapp": bool(app.state.whatsapp)}

    def check_chat_key(request: Request) -> None:
        """/chat spends LLM credit and lets the caller pick the user_id: never open by default."""
        if not settings.chat_api_key:
            raise HTTPException(404, "/chat is off: set CHAT_API_KEY to use it")
        # bytes: compare_digest rejects non-ASCII strings
        if not hmac.compare_digest(request.headers.get("X-API-Key", "").encode(), settings.chat_api_key.encode()):
            raise HTTPException(401, "bad or missing X-API-Key")

    @app.post("/chat", dependencies=[Depends(check_chat_key)])
    async def chat(body: ChatIn):
        """Channel-free endpoint for demos and curl tests."""
        reply = await run_in_threadpool(app.state.engine.handle, "api", body.user_id, body.text)
        await run_in_threadpool(app.state.engine.delivered, reply)
        return {"reply": reply.text, "intent": reply.intent, "handoff": reply.handoff,
                "booking_id": reply.booking_id, "sources": list(reply.sources)}

    @app.post("/webhook/telegram")
    async def telegram_webhook(request: Request, background: BackgroundTasks):
        tg = app.state.telegram
        if tg is None:
            raise HTTPException(404, "Telegram is not configured")
        if not tg.verify(request.headers.get("X-Telegram-Bot-Api-Secret-Token")):
            raise HTTPException(401, "bad secret token")
        for msg in tg.parse(await request.json()):
            background.add_task(process, tg, msg)  # answer 200 fast; Telegram retries slow webhooks
        return {"ok": True}

    @app.get("/webhook/whatsapp")
    def whatsapp_verify(request: Request):
        wa = app.state.whatsapp
        if wa is None:
            raise HTTPException(404, "WhatsApp is not configured")
        q = request.query_params
        challenge = wa.verify_subscription(q.get("hub.mode"), q.get("hub.verify_token"), q.get("hub.challenge"))
        if challenge is None:
            raise HTTPException(403, "verification failed")
        return PlainTextResponse(challenge)

    @app.post("/webhook/whatsapp")
    async def whatsapp_webhook(request: Request, background: BackgroundTasks):
        wa = app.state.whatsapp
        if wa is None:
            raise HTTPException(404, "WhatsApp is not configured")
        body = await request.body()
        if not wa.verify_signature(body, request.headers.get("X-Hub-Signature-256")):
            raise HTTPException(401, "bad signature")
        for msg in wa.parse(await request.json()):
            background.add_task(process, wa, msg)
        return {"ok": True}

    return app


app = create_app()
