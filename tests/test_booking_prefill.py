"""A booking request that already says something: "quiero reservar para 4 personas, ¿qué precio
tiene y para cuándo hay disponibilidad?". The bot keeps the details, answers the question from
the docs, never promises availability, and only asks for what is still missing.

Also: the price summary in the docs stays in sync with each visit's own price, and the index
rebuilds itself when /docs changes.
"""
import re
import shutil

import pytest

from app.bot import booking, intents, prompts as P
from app.bot.engine import Engine
from app.config import ROOT
from app.rag.retriever import Rag
from app.storage.db import Store, hash_user
from tests.conftest import TODAY, offline_settings

USER = "5491100000001"  # fake chat id


@pytest.fixture
def engine(settings, rag):
    return Engine(settings, rag, Store(settings.db_path), today=lambda: TODAY)


def chat(engine, *messages):
    return [engine.handle("console", USER, m) for m in messages]


# --- extractors ------------------------------------------------------------
@pytest.mark.parametrize("text,people", [
    ("quiero una reserva para 4 personas", 4),
    ("Quiero reservar, somos cuatro", 4),
    ("quiero reservar para 2 adultos el 15/03", 2),
    ("quiero reservar el 15/03 para 3", 3),
    ("quiero una reserva", None),  # "una" is not one person
    ("quiero reservar una visita", None),
    ("quiero reservar para el 15/12", None),  # 15 is a day, not people
    ("quiero reservar la degustación premium", None),
])
def test_people_are_only_taken_when_anchored(text, people):
    assert booking.find_people(text) == people


def test_date_in_passing():
    assert booking.find_date("quiero reservar el 15/03", TODAY) == (booking.date(2027, 3, 15), None)
    assert booking.find_date("quiero reservar", TODAY) == (None, None)
    assert booking.find_date("quiero reservar el 6/12", TODAY) == (None, "fecha_domingo")


@pytest.mark.parametrize("text,question", [
    ("quiero una reserva para 4 personas, que precio tiene y para cuando tendria disponibilidad?",
     "¿que precio tiene cada visita?"),
    ("quiero reservar para 2, ¿cuánto sale la degustación premium?", "¿cuánto sale la degustación premium?"),
    ("quiero reservar", "quiero reservar"),  # nothing else to ask: unchanged
])
def test_info_question_is_cut_out_of_the_booking_request(text, question):
    assert intents.info_question(text) == question


# --- flow --------------------------------------------------------------------
def test_plain_request_is_unchanged(engine):
    """The demo transcript and the README depend on this exact text."""
    for i, text in enumerate(("Quiero hacer una reserva", "quiero reservar una visita", "¿Me hacés una reserva?")):
        assert engine.handle("console", f"plain-{i}", text).text == P.BOOKING_START


def test_first_message_with_people_question_and_availability(engine):
    first = engine.handle(
        "console", USER,
        "quiero una reserva para 4 personas, que precio tiene y para cuando tendria disponibilidad?")
    assert first.intent == "reserva"
    assert P.AVAILABILITY in first.text  # fixed sentence, never the model's guess
    assert "Ya anoté: 4 personas" in first.text
    assert first.text.endswith(P.BOOKING_FIRST)

    replies = chat(engine, "Ana Pérez", "la clásica", "15/03", "+54 9 261 555-0101")
    assert "¿Para qué fecha?" in replies[1].text
    assert replies[2].text == P.ASK["telefono"]  # people already known: not asked again
    assert "Ana Pérez · Visita clásica · lunes 15 de marzo de 2027 · 4 personas" in replies[3].text

    done = engine.handle("console", USER, "sí")
    assert done.booking_id is not None
    (row,) = engine.store.bookings()
    assert (row["people"], row["visit_date"], row["status"]) == (4, "2027-03-15", "pendiente")


def test_date_and_people_given_up_front(engine):
    first = engine.handle("console", USER, "quiero reservar el 15/03 para 2 personas")
    assert "Ya anoté: 2 personas · lunes 15 de marzo de 2027" in first.text
    replies = chat(engine, "Ana Pérez", "la clásica")
    assert replies[1].text == P.ASK["telefono"]


def test_bad_date_up_front_is_explained_and_asked_again_later(engine):
    first = engine.handle("console", USER, "quiero reservar para el domingo 6/12")
    assert "domingos no hay visitas" in first.text
    assert "Más adelante te pido otra fecha" in first.text
    assert "¿Para qué fecha?" in chat(engine, "Ana Pérez", "la clásica")[-1].text


def test_big_group_up_front_goes_to_a_person(engine, settings):
    reply = engine.handle("console", USER, f"quiero reservar para {settings.max_group + 8} personas")
    assert reply.handoff
    assert not engine.store.bookings()
    assert engine.store.handoffs()[0]["reason"] == "grupo_grande"


def test_question_in_the_booking_request_does_not_count_as_unresolved(engine):
    """Like a side question: no "no lo tengo", no step towards the automatic handoff."""
    engine.handle("console", USER, "quiero reservar para 2 personas, ¿cuánto sale el Syrah?")
    conv = engine.store.get_conversation(hash_user(engine.settings.user_id_secret, "console", USER), "console")
    assert conv.unresolved == 0
    assert "last_q" not in conv.state


# --- docs -------------------------------------------------------------------------
def test_price_summary_matches_each_visit():
    """Prices live twice in visitas_y_tarifas.md (each visit + the summary): keep them equal."""
    text = (ROOT / "docs" / "visitas_y_tarifas.md").read_text(encoding="utf-8")
    summary = text.split("## Resumen de tarifas por persona", 1)[1].split("\n## ", 1)[0]
    prices = re.findall(r"Tarifa de[^:]*:\s*ARS ([\d.]+)", text)
    assert len(prices) >= 4
    for price in prices:
        assert f"ARS {price}" in summary, f"ARS {price} missing from the price summary"


def test_index_is_rebuilt_when_docs_change(tmp_path):
    docs = tmp_path / "docs"
    shutil.copytree(ROOT / "docs", docs)
    rag = Rag(offline_settings(tmp_path, docs_dir=docs))
    calls = []
    original = rag.ingest
    rag.ingest = lambda chunks=None: calls.append(1) or original(chunks)

    rag.ensure_index()
    rag.ensure_index()
    assert len(calls) == 1  # unchanged docs: no second ingest (no embedding cost)

    page = docs / "visitas_y_tarifas.md"
    page.write_text(page.read_text(encoding="utf-8").replace("12.000", "13.500"), encoding="utf-8")
    rag.ensure_index()
    assert len(calls) == 2
    assert "13.500" in rag.search("¿Cuánto sale la visita clásica?")[0].chunk.text
