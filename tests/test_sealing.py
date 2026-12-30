"""Encryption at rest: with DATA_KEY set, nothing a person wrote is readable in the database file."""
import sqlite3

import pytest
from cryptography.fernet import Fernet

from app.bot import admin
from app.bot.engine import Engine
from app.services import build_engine
from app.storage.db import Store
from app.storage.sealing import PREFIX, UNREADABLE, Sealer
from tests.conftest import TODAY

NAME, PHONE = "Ana Pérez", "2615550101"
BOOK = ["quiero reservar", NAME, "la clásica", "15/03", "2", PHONE, "sí"]


@pytest.fixture
def key():
    return Fernet.generate_key().decode()


def make_engine(settings, rag, key=""):
    return Engine(settings, rag, Store(settings.db_path, key=key), today=lambda: TODAY)


def talk(engine, *texts, user="u1"):
    for text in texts:
        reply = engine.handle("telegram", user, text)
    return reply


def raw_dump(path) -> str:
    """Every value of every table, as someone who stole the file would read it."""
    conn = sqlite3.connect(path)
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        return "\n".join(str(row) for t in tables for row in conn.execute(f"SELECT * FROM {t}"))
    finally:
        conn.close()


def test_nothing_personal_is_readable_in_any_table(settings, rag, key):
    engine = make_engine(settings, rag, key)
    talk(engine, *BOOK)
    talk(engine, *BOOK[:-1], user="u2")  # left halfway: name and phone only in the saved state
    talk(engine, f"soy {NAME}, quiero hablar con una persona, mi tel es {PHONE}", user="u3")
    admin.handle(engine.store, f"/confirmar 1 te esperamos {NAME}")
    dump = raw_dump(settings.db_path)
    assert PREFIX in dump
    for secret in (NAME, "Pérez", PHONE, PHONE[-6:]):
        assert secret not in dump
    file_bytes = settings.db_path.read_bytes()  # and not in leftover pages either
    assert NAME.encode() not in file_bytes and PHONE.encode() not in file_bytes


def test_without_a_key_that_same_check_finds_them(settings, rag):
    talk(make_engine(settings, rag), *BOOK)
    dump = raw_dump(settings.db_path)
    assert NAME in dump and PHONE in dump


def test_staff_and_customer_still_read_everything(settings, rag, key):
    engine = make_engine(settings, rag, key)
    done = talk(engine, *BOOK)
    b = engine.store.booking(done.booking_id)
    assert b["name"] == NAME and PHONE in b["phone"].replace(" ", "")
    assert engine.store.bookings() == [b] == engine.store.user_bookings(b["user_hash"])
    assert NAME in admin.handle(engine.store, "/reservas")
    admin.handle(engine.store, "/confirmar 1 los esperamos 10:30")
    assert "«los esperamos 10:30»" in talk(engine, "¿Cuánto sale el Malbec Reserva 2021?").text
    assert [m["text"] for m in engine.store.messages(b["user_hash"])][2] == NAME
    talk(engine, "quiero hablar con una persona")
    assert engine.store.handoffs()[-1]["last_message"] == "quiero hablar con una persona"


def test_a_booking_survives_a_restart_halfway(settings, rag, key):
    talk(make_engine(settings, rag, key), *BOOK[:3])
    talk(make_engine(settings, rag, key), *BOOK[3:])
    assert Store(settings.db_path, key=key).bookings()[0]["name"] == NAME


def test_rows_from_before_the_key_are_still_read(settings, rag, key):
    talk(make_engine(settings, rag), *BOOK)
    talk(make_engine(settings, rag), *BOOK[:3], user="u2")
    engine = make_engine(settings, rag, key)
    assert engine.store.bookings()[0]["name"] == NAME
    talk(engine, *BOOK[3:], user="u2")
    assert [b["name"] for b in engine.store.bookings()] == [NAME, NAME]


@pytest.mark.parametrize("other", ["", Fernet.generate_key().decode()])
def test_a_lost_or_wrong_key_hides_the_data_but_breaks_nothing(settings, rag, key, other):
    talk(make_engine(settings, rag, key), *BOOK)
    talk(make_engine(settings, rag, key), *BOOK[:3], user="u2")
    engine = make_engine(settings, rag, other)
    listing = admin.handle(engine.store, "/reservas")
    assert "#1" in listing and UNREADABLE in listing and NAME not in listing
    assert talk(engine, "hola").intent == "saludo"
    # the unreadable half-finished booking is dropped: it starts again instead of failing
    assert talk(engine, "15/03", user="u2").intent != "error"


def test_an_invalid_key_stops_the_startup_and_is_not_shown(settings):
    with pytest.raises(ValueError, match="DATA_KEY is not a valid key") as e:
        build_engine(settings.with_(data_key="clave-corta"))
    assert "clave-corta" not in str(e.value)


def test_build_engine_uses_the_key(settings, key):
    engine = build_engine(settings.with_(data_key=key))
    engine.store.add_booking("h", "api", NAME, "2027-03-15", 2, PHONE)
    assert NAME not in raw_dump(settings.db_path)
    assert engine.store.bookings()[0]["name"] == NAME


def test_seal_keeps_none_and_never_repeats_a_ciphertext(key):
    s = Sealer(key)
    assert s.seal(None) is None and s.open(None) is None
    assert s.seal("x") != s.seal("x")
    assert s.open(s.seal(PREFIX + "ñ")) == PREFIX + "ñ"
