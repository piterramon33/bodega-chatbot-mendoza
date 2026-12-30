"""Wiring: build the engine and the channels from Settings (used by main.py and scripts/)."""
from __future__ import annotations

import logging

from app.bot.engine import Engine, Notifier
from app.channels.telegram import TelegramChannel
from app.channels.whatsapp import WhatsAppChannel
from app.rag.retriever import Rag
from app.storage.db import Store

log = logging.getLogger("bodega")


def build_telegram(settings) -> TelegramChannel | None:
    if not settings.telegram_bot_token:
        return None
    return TelegramChannel(settings.telegram_bot_token, settings.telegram_webhook_secret)


def build_whatsapp(settings) -> WhatsAppChannel | None:
    if not (settings.whatsapp_token and settings.whatsapp_phone_number_id):
        return None
    return WhatsAppChannel(
        settings.whatsapp_token,
        settings.whatsapp_phone_number_id,
        settings.whatsapp_verify_token,
        settings.whatsapp_app_secret,
        settings.whatsapp_api_version,
    )


def build_notifier(settings, telegram: TelegramChannel | None) -> Notifier | None:
    """Handoff and booking alerts go to ADMIN_CHAT_ID on Telegram when configured; otherwise to the log."""
    if telegram and settings.admin_chat_id:
        return lambda text: telegram.send_sync(settings.admin_chat_id, text)
    return lambda text: log.warning("alert: %s", text.replace("\n", " | "))


def build_engine(settings, notifier: Notifier | None = None) -> Engine:
    if settings.user_id_secret == "dev-only-change-me":
        log.warning("USER_ID_SECRET is the default value; set your own in .env")
    if not settings.data_key:
        log.warning("DATA_KEY is not set: names, phones and messages are stored in plain text")
    store = Store(settings.db_path, key=settings.data_key)  # first: a bad key stops here, before the slow part
    rag = Rag(settings)
    chunks = rag.ensure_index()
    log.info("index ready: %d chunks (%s)", chunks, rag.embedder.name)
    return Engine(settings, rag, store, notifier=notifier)
