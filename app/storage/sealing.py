"""Encryption of what people write, before it reaches SQLite.

A name or a phone number does not only end up in `booking_requests`: it is also in the logged
messages, in the half-finished booking kept in `conversations` and in the last message of a
handoff. So the Store seals all of those, not just two columns.

Fernet (AES-128-CBC + HMAC-SHA256) from `cryptography`, keyed with DATA_KEY. Without a key,
text is stored as it is. This protects a leaked database file or backup; it does not protect a
machine where the .env can be read too.
"""
from __future__ import annotations

PREFIX = "enc:v1:"  # tells sealed text from rows written before there was a key
UNREADABLE = "[dato cifrado: falta la clave correcta]"
NEW_KEY = 'python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'


class Sealer:
    def __init__(self, key: str = ""):
        self._fernet = None
        if key:
            from cryptography.fernet import Fernet  # only when it is used: keeps the startup light

            try:
                self._fernet = Fernet(key.encode())
            except ValueError as e:  # fail at startup, not when somebody confirms a booking
                raise ValueError(f"DATA_KEY is not a valid key. Create one with: {NEW_KEY}") from e

    def seal(self, text: str | None) -> str | None:
        if text is None or self._fernet is None:
            return text
        return PREFIX + self._fernet.encrypt(text.encode()).decode()

    def open(self, text: str | None) -> str | None:
        """The original text, or UNREADABLE: a lost key must not break the staff's list."""
        if text is None or not text.startswith(PREFIX):
            return text
        if self._fernet is None:
            return UNREADABLE
        from cryptography.fernet import InvalidToken

        try:
            return self._fernet.decrypt(text[len(PREFIX):].encode()).decode()
        except InvalidToken:
            return UNREADABLE
