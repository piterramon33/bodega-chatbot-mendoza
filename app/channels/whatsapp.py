"""WhatsApp Cloud API channel (Meta Graph API webhooks).

Tested with unit tests against Meta's documented payloads, not against a live
Meta app (that needs a Meta Business account and a verified number).
"""
from __future__ import annotations

import hashlib
import hmac

import httpx

from .base import IncomingMessage

GRAPH = "https://graph.facebook.com"


class WhatsAppChannel:
    name = "whatsapp"

    def __init__(self, token: str, phone_number_id: str, verify_token: str, app_secret: str = "",
                 api_version: str = "v21.0", graph: str = GRAPH):
        self.token = token
        self.phone_number_id = phone_number_id
        self.verify_token = verify_token
        self.app_secret = app_secret
        self.api_version = api_version
        self.graph = graph

    def verify_subscription(self, mode: str | None, token: str | None, challenge: str | None) -> str | None:
        """GET handshake: Meta sends hub.mode=subscribe, hub.verify_token, hub.challenge."""
        if mode == "subscribe" and challenge and self.verify_token and hmac.compare_digest(
            token or "", self.verify_token
        ):
            return challenge
        return None

    def verify_signature(self, body: bytes, header: str | None) -> bool:
        """POST payloads are signed: X-Hub-Signature-256 = sha256=HMAC(app_secret, raw body)."""
        if not self.app_secret:  # dev mode: no app secret configured
            return True
        expected = "sha256=" + hmac.new(self.app_secret.encode(), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(header or "", expected)

    def parse(self, payload: dict) -> list[IncomingMessage]:
        out = []
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                for m in change.get("value", {}).get("messages", []):  # "statuses" updates have none
                    text = m.get("text", {}).get("body", "") if m.get("type") == "text" else ""
                    out.append(IncomingMessage(self.name, m["from"], m["from"], text))
        return out

    async def send(self, chat_id: str, text: str) -> None:
        url = f"{self.graph}/{self.api_version}/{self.phone_number_id}/messages"
        body = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": chat_id,
            "type": "text",
            "text": {"preview_url": False, "body": text},
        }
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(url, json=body, headers={"Authorization": f"Bearer {self.token}"})
            r.raise_for_status()
