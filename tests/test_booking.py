"""Booking flow: collects name, visit, date, people and phone, then stores a *pending* request."""
from datetime import date

import pytest

from app.bot import booking
from app.bot.engine import Engine
from app.storage.db import Store
from tests.conftest import TODAY

USER = "5491100000000"  # fake chat id


@pytest.fixture
def engine(settings, rag):
    return Engine(settings, rag, Store(settings.db_path), today=lambda: TODAY)


def chat(engine, *messages, channel="console", user=USER):
    return [engine.handle(channel, user, m) for m in messages]


def test_happy_path_saves_pending_request(engine):
    replies = chat(engine, "Hola", "Quiero hacer una reserva", "me llamo ana pérez", "la clásica", "15/03", "somos 4",
                   "+54 9 261 555-0101", "sí")
    assert "a nombre de quién" in replies[1].text
    assert "Ana Pérez" in replies[2].text
    assert "Reviso: Ana Pérez · Visita clásica · lunes 15 de marzo de 2027 · 4 personas · tel. +5492615550101." in replies[6].text
    assert "ARS 48.000 en total" in replies[6].text

    done = replies[-1]
    assert done.booking_id is not None
    assert "pendiente" in done.text.lower()
    assert "no es una reserva confirmada" in done.text

    rows = engine.store.bookings()
    assert len(rows) == 1
    row = rows[0]
    assert (row["name"], row["visit_date"], row["people"], row["phone"], row["status"]) == (
        "Ana Pérez", "2027-03-15", 4, "+5492615550101", "pendiente")
    assert row["user_hash"] != USER and len(row["user_hash"]) == 64


def test_flow_state_is_cleared_after_saving(engine):
    chat(engine, "reservar", "Juan", "1", "10/12", "2", "2615550101", "si")
    # next message is a normal question again, not a booking step
    reply = engine.handle("console", USER, "¿Cuánto cuesta la degustación premium?")
    assert reply.intent == "consulta"
    assert "28.000" in reply.text


@pytest.mark.parametrize(
    "bad_date,hint",
    [
        ("el día que puedas", "No entendí la fecha"),
        ("31/02", "No entendí la fecha"),
        ("2026-11-20", "Esa fecha ya pasó"),
        ("mañana", "48 horas"),
        ("6/12", "domingos no hay visitas"),  # 6 Dec 2026 is a Sunday
        ("15/03/2029", "próximos 12 meses"),
    ],
)
def test_invalid_dates_are_rejected_and_asked_again(engine, bad_date, hint):
    replies = chat(engine, "quiero reservar", "Ana", "1", bad_date)
    assert hint in replies[-1].text
    assert "fecha" in replies[-1].text.lower()
    assert engine.store.get_conversation(_hash(engine), "console").state["step"] == "fecha"
    assert engine.store.bookings() == []


def _hash(engine):
    from app.storage.db import hash_user
    return hash_user(engine.settings.user_id_secret, "console", USER)


def test_invalid_people_and_phone_are_asked_again(engine):
    replies = chat(engine, "quiero reservar", "Ana", "1", "15/03", "muchos", "4", "123", "261 555 0101")
    assert "cantidad de personas" in replies[4].text
    assert "teléfono no parece válido" in replies[6].text
    assert "¿La dejo cargada?" in replies[7].text


def test_cancel_mid_flow_saves_nothing(engine):
    replies = chat(engine, "quiero reservar", "Ana", "cancelar")
    assert "cancelé" in replies[-1].text
    assert engine.store.bookings() == []
    assert engine.store.get_conversation(_hash(engine), "console").state == {}


def test_answering_no_at_confirmation_discards(engine):
    chat(engine, "quiero reservar", "Ana", "1", "15/03", "2", "2615550101", "no")
    assert engine.store.bookings() == []


def test_side_question_is_answered_and_flow_resumes(engine):
    replies = chat(engine, "quiero reservar", "Ana", "1", "¿A qué hora abren los sábados?")
    side = replies[-1]
    assert "10:00" in side.text
    assert "horarios.md" in side.text  # still cites its source
    assert "Seguimos con tu reserva" in side.text
    # the flow is still waiting for the date
    nxt = engine.handle("console", USER, "15/03")
    assert "¿Cuántas personas" in nxt.text


def test_question_at_name_step_is_not_taken_as_a_name(engine):
    replies = chat(engine, "quiero reservar", "cuanto sale la visita clasica")
    assert "Seguimos con tu reserva" in replies[-1].text
    assert "12.000" in replies[-1].text


def test_big_group_goes_to_a_person(engine):
    replies = chat(engine, "quiero reservar", "Ana", "1", "15/03", "20")
    assert replies[-1].handoff
    assert "más de 12 personas" in replies[-1].text
    assert engine.store.bookings() == []
    assert engine.store.handoffs()[0]["reason"] == "grupo_grande"


def test_questions_about_bookings_go_to_the_docs(engine):
    reply = engine.handle("console", USER, "¿Cómo cancelo una reserva?")
    assert reply.intent == "consulta"
    assert "politica_reservas.md" in reply.text


# --- parsers ---------------------------------------------------------------

@pytest.mark.parametrize(
    "text,expected",
    [
        ("15/03", date(2027, 3, 15)),
        ("15-3-2027", date(2027, 3, 15)),
        ("2027-03-15", date(2027, 3, 15)),
        ("15 de marzo", date(2027, 3, 15)),
        ("el 15 de marzo de 2027", date(2027, 3, 15)),
        ("pasado mañana", date(2026, 12, 3)),
        ("10/12", date(2026, 12, 10)),
    ],
)
def test_parse_date(text, expected):
    assert booking.parse_date(text, TODAY) == (expected, None)


@pytest.mark.parametrize("text,expected", [("4", 4), ("somos 4", 4), ("vamos cuatro", 4), ("una", 1), ("0", None)])
def test_parse_people(text, expected):
    assert booking.parse_people(text)[0] == expected


@pytest.mark.parametrize(
    "text,expected",
    [("+54 9 261 555-0101", "+5492615550101"), ("(261) 555-0101", "2615550101"), ("123", None), ("mi cel", None)],
)
def test_parse_phone(text, expected):
    assert booking.parse_phone(text)[0] == expected


@pytest.mark.parametrize(
    "text,expected",
    [("ana", "Ana"), ("Soy María José", "María José"), ("O'Higgins", "O'Higgins"), ("12345", None), ("a", None)],
)
def test_parse_name(text, expected):
    assert booking.parse_name(text)[0] == expected
