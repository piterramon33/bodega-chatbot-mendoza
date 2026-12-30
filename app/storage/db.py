"""SQLite storage: conversations, messages, pending booking requests and handoffs.

User IDs are never stored: every row carries an HMAC-SHA256 of "channel:user_id"
keyed with USER_ID_SECRET. A plain SHA-256 of a Telegram ID or phone number could be
reversed by hashing every possible ID; with a secret key it cannot.

With DATA_KEY set, everything a person wrote is encrypted too: names, phones, messages,
conversation state, handoffs and staff notes (see sealing.py). Callers always get plain text.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .sealing import UNREADABLE, Sealer

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    user_hash   TEXT PRIMARY KEY,
    channel     TEXT NOT NULL,
    state_json  TEXT NOT NULL DEFAULT '{}',
    unresolved  INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_hash   TEXT NOT NULL,
    channel     TEXT NOT NULL,
    role        TEXT NOT NULL CHECK (role IN ('user', 'bot')),
    text        TEXT NOT NULL,
    intent      TEXT,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS booking_requests (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_hash   TEXT NOT NULL,
    channel     TEXT NOT NULL,
    name        TEXT NOT NULL,
    visit_date  TEXT NOT NULL,          -- YYYY-MM-DD
    people      INTEGER NOT NULL,
    phone       TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pendiente',  -- pendiente | confirmada | rechazada
    created_at  TEXT NOT NULL,
    visit       TEXT,                   -- which visit; NULL in requests older than this column
    note        TEXT,                   -- what the staff added to its decision, for the customer
    notified_at TEXT                    -- when the customer was told the decision
);
CREATE TABLE IF NOT EXISTS handoffs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_hash     TEXT NOT NULL,
    channel       TEXT NOT NULL,
    reason        TEXT NOT NULL,        -- pedido | sin_resolver | grupo_grande
    last_message  TEXT,
    status        TEXT NOT NULL DEFAULT 'abierta',
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_user ON messages(user_hash, id);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def hash_user(secret: str, channel: str, user_id: str | int) -> str:
    return hmac.new(secret.encode(), f"{channel}:{user_id}".encode(), hashlib.sha256).hexdigest()


@dataclass
class Conversation:
    user_hash: str
    channel: str
    state: dict = field(default_factory=dict)
    unresolved: int = 0


class Store:
    def __init__(self, path: str | Path, key: str = ""):
        self._sealer = Sealer(key)
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)
            columns = {r["name"] for r in c.execute("PRAGMA table_info(booking_requests)")}
            for name in ("visit", "note", "notified_at"):  # database created by an earlier version
                if name not in columns:
                    c.execute(f"ALTER TABLE booking_requests ADD COLUMN {name} TEXT")

    @contextmanager
    def _conn(self):
        # one short-lived connection per operation: safe across FastAPI worker threads
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _opened(self, row: sqlite3.Row, *columns: str) -> dict:
        d = dict(row)
        d.update({c: self._sealer.open(d[c]) for c in columns})
        return d

    def _booking_row(self, row: sqlite3.Row) -> dict:
        return self._opened(row, "name", "phone", "note")

    # --- conversations --------------------------------------------------
    def get_conversation(self, user_hash: str, channel: str) -> Conversation:
        with self._conn() as c:
            row = c.execute("SELECT * FROM conversations WHERE user_hash = ?", (user_hash,)).fetchone()
        if row is None:
            return Conversation(user_hash, channel)
        state = self._sealer.open(row["state_json"])
        # without the right key the conversation starts again
        return Conversation(user_hash, row["channel"], {} if state == UNREADABLE else json.loads(state), row["unresolved"])

    def save_conversation(self, conv: Conversation) -> None:
        ts = now_iso()
        with self._conn() as c:
            c.execute(
                """INSERT INTO conversations (user_hash, channel, state_json, unresolved, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(user_hash) DO UPDATE SET
                     state_json = excluded.state_json,
                     unresolved = excluded.unresolved,
                     updated_at = excluded.updated_at""",
                (conv.user_hash, conv.channel, self._sealer.seal(json.dumps(conv.state, ensure_ascii=False)),
                 conv.unresolved, ts, ts),
            )

    # --- messages -------------------------------------------------------
    def log(self, user_hash: str, channel: str, role: str, text: str, intent: str | None = None) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO messages (user_hash, channel, role, text, intent, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (user_hash, channel, role, self._sealer.seal(text), intent, now_iso()),
            )

    def messages(self, user_hash: str) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM messages WHERE user_hash = ? ORDER BY id", (user_hash,)).fetchall()
        return [self._opened(r, "text") for r in rows]

    # --- booking requests and handoffs -----------------------------------
    def add_booking(self, user_hash: str, channel: str, name: str, visit_date: str, people: int, phone: str,
                    visit: str | None = None) -> int:
        with self._conn() as c:
            cur = c.execute(
                """INSERT INTO booking_requests (user_hash, channel, name, visit_date, people, phone, status, created_at,
                                                visit)
                   VALUES (?, ?, ?, ?, ?, ?, 'pendiente', ?, ?)""",
                (user_hash, channel, self._sealer.seal(name), visit_date, people, self._sealer.seal(phone), now_iso(),
                 visit),
            )
            return int(cur.lastrowid)

    def add_handoff(self, user_hash: str, channel: str, reason: str, last_message: str | None) -> int:
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO handoffs (user_hash, channel, reason, last_message, created_at) VALUES (?, ?, ?, ?, ?)",
                (user_hash, channel, reason, self._sealer.seal(last_message), now_iso()),
            )
            return int(cur.lastrowid)

    def bookings(self) -> list[dict]:
        with self._conn() as c:
            return [self._booking_row(r) for r in c.execute("SELECT * FROM booking_requests ORDER BY id").fetchall()]

    def booking(self, booking_id: int) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM booking_requests WHERE id = ?", (booking_id,)).fetchone()
        return self._booking_row(row) if row else None

    def user_bookings(self, user_hash: str) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM booking_requests WHERE user_hash = ? ORDER BY id", (user_hash,))
            return [self._booking_row(r) for r in rows.fetchall()]

    def decide_booking(self, booking_id: int, status: str, note: str = "") -> bool:
        """Confirm or reject. The staff can correct itself until the customer has been told."""
        with self._conn() as c:
            cur = c.execute(
                "UPDATE booking_requests SET status = ?, note = ? WHERE id = ? AND notified_at IS NULL",
                (status, self._sealer.seal(note or None), booking_id),
            )
            return cur.rowcount == 1

    def untold_decisions(self, user_hash: str) -> list[dict]:
        return [b for b in self.user_bookings(user_hash) if b["status"] != "pendiente" and not b["notified_at"]]

    def mark_told(self, booking_id: int, status: str) -> None:
        """Only if the decision is still the one the customer read."""
        with self._conn() as c:
            c.execute("UPDATE booking_requests SET notified_at = ? WHERE id = ? AND status = ?",
                      (now_iso(), booking_id, status))

    def handoffs(self) -> list[dict]:
        with self._conn() as c:
            return [self._opened(r, "last_message") for r in c.execute("SELECT * FROM handoffs ORDER BY id").fetchall()]
