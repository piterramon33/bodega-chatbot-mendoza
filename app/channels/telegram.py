"""Telegram Bot API channel (webhook + optional long polling for local tests)."""
from __future__ import annotations

import hmac

import httpx

from .base import IncomingMessage

API = "https://api.telegram.org"


class TelegramChannel:
    name = "telegram"

    def __init__(self, token: str, webhook_secret: str = "", api: str = API):
        self.token = token
        self.webhook_secret = webhook_secret
        self.api = api

    def _url(self, method: str) -> str:
        return f"{self.api}/bot{self.token}/{method}"

    def verify(self, header_secret: str | None) -> bool:
        """Telegram echoes setWebhook's secret_token in X-Telegram-Bot-Api-Secret-Token."""
        if not self.webhook_secret:  # dev mode: no secret configured
            return True
        return hmac.compare_digest(header_secret or "", self.webhook_secret)

    def parse(self, update: dict) -> list[IncomingMessage]:
        msg = update.get("message") or update.get("edited_message")
        if not msg or "from" not in msg or "chat" not in msg:
            return []  # channel posts, member updates, callbacks...: ignored
        return [IncomingMessage(self.name, str(msg["from"]["id"]), str(msg["chat"]["id"]), msg.get("text", ""))]

    async def send(self, chat_id: str, text: str) -> None:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(self._url("sendMessage"), json={"chat_id": chat_id, "text": text})
            r.raise_for_status()

    def send_sync(self, chat_id: str, text: str) -> None:
        r = httpx.post(self._url("sendMessage"), json={"chat_id": chat_id, "text": text}, timeout=15)
        r.raise_for_status()

    # --- helpers used by scripts/ ----------------------------------------
    def call(self, method: str, **params) -> dict:
        r = httpx.post(self._url(method), json=params, timeout=40)
        r.raise_for_status()
        return r.json()
