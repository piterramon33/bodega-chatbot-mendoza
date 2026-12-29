"""Staff commands: list the booking requests, confirm or reject them.

    /reservas                      pending requests (/reservas todas: every one)
    /confirmar 3 a las 10:30       confirm request #3; the text after the number is optional
    /rechazar 3 ese día no hay lugar

They run outside Engine.handle on purpose: the engine logs every reply, which would copy
names and phones into `messages`, and it also serves /chat, where the caller picks the user_id.
Whoever calls handle() must have checked that the message comes from the staff.
"""
from __future__ import annotations

import re

from app.channels.base import IncomingMessage
from app.storage.db import Store

from . import booking
from . import prompts as P

MAX_LISTED = 20  # Telegram cuts messages at 4096 characters
MAX_NOTE = 300
_COMMAND = re.compile(r"^/(reservas|confirmar|rechazar)(?:@\w+)?(?:\s+(.*))?$", re.I | re.S)
_DECISION = re.compile(r"^#?(\d{1,9})(?:[\s:,.-]+(.*))?$", re.S)
_STATUS = {"confirmar": "confirmada", "rechazar": "rechazada"}


def from_staff(msg: IncomingMessage, admin_chat_id: str) -> bool:
    """Only the Telegram chat in ADMIN_CHAT_ID; with no such chat configured, nobody."""
    return bool(admin_chat_id) and msg.channel == "telegram" and msg.chat_id == str(admin_chat_id)


def handle(store: Store, text: str) -> str | None:
    """The answer to a staff command, or None when the text is not one."""
    m = _COMMAND.match((text or "").strip())
    if not m:
        return None
    command, rest = m[1].lower(), (m[2] or "").strip()
    if command == "reservas":
        return _list(store, everything=rest.lower().startswith("toda"))
    d = _DECISION.match(rest)
    if not d:
        return P.ADMIN_USAGE.format(command=command)
    return _decide(store, int(d[1]), _STATUS[command], (d[2] or "").strip()[:MAX_NOTE])


def _list(store: Store, everything: bool) -> str:
    rows = [b for b in store.bookings() if everything or b["status"] == "pendiente"]
    if not rows:
        return P.ADMIN_NONE if everything else P.ADMIN_NONE_PENDING
    rows.sort(key=lambda b: (b["visit_date"], b["id"]))
    lines = [
        f"#{b['id']} · {booking.describe(b)} · {b['name']} · tel. {b['phone']}"
        + (f" · {b['status']}" if everything else "")
        for b in rows[:MAX_LISTED]
    ]
    if len(rows) > MAX_LISTED:
        lines.append(P.ADMIN_MORE.format(n=len(rows) - MAX_LISTED))
    title = P.ADMIN_ALL if everything else P.ADMIN_PENDING
    return "\n".join([title.format(n=len(rows)), *lines, "", P.ADMIN_HELP])


def _decide(store: Store, booking_id: int, status: str, note: str) -> str:
    done = store.decide_booking(booking_id, status, note)
    b = store.booking(booking_id)
    if b is None:
        return P.ADMIN_UNKNOWN.format(id=booking_id)
    if not done:
        return P.ADMIN_ALREADY_TOLD.format(id=booking_id, status=b["status"], phone=b["phone"])
    text = P.ADMIN_DECIDED.format(id=booking_id, status=status, name=b["name"], details=booking.describe(b),
                                  phone=b["phone"])
    return text + (P.ADMIN_NOTE.format(note=note) if note else "")
