"""Handoff to a person (on request or after 2 unresolved answers) and user-ID privacy."""
import sqlite3

import pytest

from app.bot import intents
from app.bot.engine import Engine
from app.storage.db import Store, hash_user
from tests.conftest import TODAY

USER = "987654321"
OFF_TOPIC = ["¿Cuál es la capital de Francia?", "¿Quién ganó el mundial?", "Recomendame una película"]


@pytest.fixture
def alerts():
    return []


@pytest.fixture
def engine(settings, rag, alerts):
    return Engine(settings, rag, Store(settings.db_path), today=lambda: TODAY, notifier=alerts.append)


def test_explicit_request_hands_off(engine, alerts):
    reply = engine.handle("telegram", USER, "Quiero hablar con una persona")
    assert reply.handoff
    assert "persona del equipo" in reply.text
    (row,) = engine.store.handoffs()
    assert row["reason"] == "pedido" and row["status"] == "abierta"
    assert len(alerts) == 1 and "Derivación #1 (pedido)" in alerts[0]


def test_two_unresolved_answers_hand_off(engine):
    first = engine.handle("telegram", USER, OFF_TOPIC[0])
    assert not first.handoff
    assert "no lo tengo en mi información" in first.text
    assert "persona del equipo" in first.text  # offers a person
    second = engine.handle("telegram", USER, OFF_TOPIC[1])
    assert second.handoff
    assert engine.store.handoffs()[0]["reason"] == "sin_resolver"


def test_resolved_answer_resets_the_counter(engine):
    engine.handle("telegram", USER, OFF_TOPIC[0])
    engine.handle("telegram", USER, "¿Cuánto sale el Malbec Reserva 2021?")
    third = engine.handle("telegram", USER, OFF_TOPIC[1])
    assert not third.handoff
    assert engine.store.handoffs() == []


def test_accepting_the_offer_hands_off(engine):
    engine.handle("telegram", USER, OFF_TOPIC[0])
    reply = engine.handle("telegram", USER, "sí, dale")
    assert reply.handoff


def test_declining_the_offer_does_not(engine):
    engine.handle("telegram", USER, OFF_TOPIC[0])
    reply = engine.handle("telegram", USER, "no, gracias")
    assert not reply.handoff
    assert engine.store.handoffs() == []


def test_alert_failure_does_not_break_the_reply(settings, rag):
    def broken(_):
        raise RuntimeError("telegram down")

    eng = Engine(settings, rag, Store(settings.db_path), notifier=broken)
    assert eng.handle("telegram", USER, "pasame con un humano").handoff


@pytest.mark.parametrize(
    "text",
    ["quiero hablar con una persona", "Me podés pasar con alguien del equipo?", "humano", "/humano",
     "necesito que me atienda una persona"],
)
def test_wants_human(text):
    assert intents.wants_human(text)


@pytest.mark.parametrize("text", ["¿Cuántas personas entran por turno?", "quiero reservar para 4 personas"])
def test_not_wants_human(text):
    assert not intents.wants_human(text)


# --- privacy ---------------------------------------------------------------

def test_raw_user_id_is_never_stored(engine, settings):
    engine.handle("telegram", USER, "Hola")
    engine.handle("telegram", USER, "Quiero hablar con una persona")
    raw = settings.db_path.read_bytes()
    assert USER.encode() not in raw
    with sqlite3.connect(settings.db_path) as c:
        hashes = {r[0] for r in c.execute("SELECT user_hash FROM messages")}
    assert hashes == {hash_user(settings.user_id_secret, "telegram", USER)}


def test_conversation_is_logged(engine, settings):
    engine.handle("telegram", USER, "Hola")
    msgs = engine.store.messages(hash_user(settings.user_id_secret, "telegram", USER))
    assert [m["role"] for m in msgs] == ["user", "bot"]
    assert msgs[1]["intent"] == "saludo"


def test_hash_depends_on_secret_and_channel():
    a = hash_user("s1", "telegram", 1)
    assert a == hash_user("s1", "telegram", 1)
    assert a != hash_user("s2", "telegram", 1)
    assert a != hash_user("s1", "whatsapp", 1)
