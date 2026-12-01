"""The channel interface. A channel turns a provider payload into IncomingMessages and
sends text back. The engine never knows which channel it is talking to, so adding
a new one (Instagram, web widget...) means writing one more class like these."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class IncomingMessage:
    channel: str  # "telegram" | "whatsapp" | "console" | "api"
    user_id: str  # provider user id; hashed before it is stored
    chat_id: str  # where to send the reply (kept in memory only)
    text: str  # "" for stickers, audio, images...


class Channel(Protocol):
    name: str

    def parse(self, payload: dict) -> list[IncomingMessage]: ...

    async def send(self, chat_id: str, text: str) -> None: ...
