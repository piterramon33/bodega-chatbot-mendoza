"""Which visit is being booked: read from the docs, chosen by name or number, only in season,
and never on a day the winery is closed."""
import sqlite3
from datetime import date

import pytest

from app.bot import booking, visits as V
from app.bot.engine import Engine
from app.config import ROOT
from app.storage.db import Store, hash_user
from tests.conftest import TODAY

USER = "5491100000002"  # fake chat id
VISITS = V.load_visits(ROOT / "docs")


@pytest.fixture
def engine(settings, rag):
    return Engine(settings, rag, Store(settings.db_path), today=lambda: TODAY)


def chat(engine, *messages):
    return [engine.handle("console", USER, m) for m in messages]


def state(engine):
    return engine.store.get_conversation(hash_user(engine.settings.user_id_secret, "console", USER), "console").state


# --- the catalogue -------------------------------------------------------------
def test_visits_come_from_the_docs():
    assert [(v.name, v.price, v.months) for v in VISITS] == [
        ("Visita clásica", 12000, ()), ("Degustación premium", 28000, ()),
        ("Experiencia vendimia", 35000, (2, 3, 4)), ("Almuerzo de pasos", 65000, ())]


def test_season_can_cross_the_new_year():
    assert V._visit("Atardecer (de noviembre a febrero)", "10.000").months == (11, 12, 1, 2)


@pytest.mark.parametrize("text,name", [
    ("1", "Visita clásica"), ("la 2", "Degustación premium"), ("opción 4", "Almuerzo de pasos"),
    ("la clásica", "Visita clásica"), ("PREMIUM", "Degustación premium"), ("el almuerzo", "Almuerzo de pasos"),
    ("vendimia", "Experiencia vendimia"),
    ("5", None), ("0", None), ("una visita", None), ("la premium o la clásica", None), ("no sé", None),
])
def test_parse_visit(text, name):
    visit, error = V.parse_visit(text, VISITS)
    assert (visit.name if visit else None) == name
    assert (error is None) == (name is not None)


# --- closed days ----------------------------------------------------------------
@pytest.mark.parametrize("year,day", [(2026, date(2026, 4, 3)), (2027, date(2027, 3, 26)), (2028, date(2028, 4, 14))])
def test_good_friday(year, day):
    assert booking.good_friday(year) == day


@pytest.mark.parametrize("text", ["1/1", "25/12", "26/03/2027", "1 de enero"])
def test_closed_days_are_rejected(text):
    assert booking.parse_date(text, TODAY) == (None, "fecha_cerrado")


def test_closed_days_match_the_docs():
    text = (ROOT / "docs" / "horarios.md").read_text(encoding="utf-8")
    assert "cierra el 1 de enero, el Viernes Santo, el 1 de mayo y el 25 de diciembre" in text


# --- the flow ----------------------------------------------------------------------
def test_flow_asks_for_the_visit_and_stores_it(engine):
    replies = chat(engine, "quiero reservar", "Ana", "la 2", "15/03", "2", "2615550101", "sí")
    assert "2. Degustación premium: ARS 28.000" in replies[1].text
    assert "3. Experiencia vendimia (de febrero a abril): ARS 35.000" in replies[1].text
    assert "ARS 28.000 por persona, ARS 56.000 en total si son todos adultos" in replies[5].text
    assert engine.store.bookings()[0]["visit"] == "Degustación premium"


def test_one_person_gets_no_total(engine):
    last = chat(engine, "quiero reservar", "Ana", "la clásica", "15/03", "1", "2615550101")[-1]
    assert "Tarifa: ARS 12.000." in last.text
    assert "en total" not in last.text


def test_unclear_visit_is_asked_again(engine):
    last = chat(engine, "quiero reservar", "Ana", "cualquiera")[-1]
    assert "No me quedó claro cuál" in last.text and "1. Visita clásica" in last.text
    assert state(engine)["step"] == "visita"


def test_question_about_a_visit_does_not_choose_it(engine):
    last = chat(engine, "quiero reservar", "Ana", "¿cuánto sale la degustación premium?")[-1]
    assert last.intent == "consulta_en_reserva" and "28.000" in last.text.split("Seguimos")[0]
    assert "visit" not in state(engine)["data"]


def test_out_of_season_date_is_asked_again(engine):
    replies = chat(engine, "quiero reservar", "Ana", "vendimia", "18/12", "16/03")
    assert "solo de febrero a abril" in replies[3].text and "¿Para qué fecha?" in replies[3].text
    assert "¿Cuántas personas" in replies[4].text


def test_visit_can_be_changed_when_the_season_does_not_fit(engine):
    replies = chat(engine, "quiero reservar", "Ana", "vendimia", "18/12", "mejor la clásica", "18/12")
    assert "Anotado: Visita clásica" in replies[4].text
    assert state(engine)["data"]["visit"] == "Visita clásica"
    assert "¿Cuántas personas" in replies[5].text


def test_visit_named_up_front_is_not_asked_again(engine):
    replies = chat(engine, "quiero reservar la degustación premium para 2 personas", "Ana")
    assert "Ya anoté: Degustación premium · 2 personas" in replies[0].text
    assert "¿Para qué fecha?" in replies[1].text


def test_out_of_season_up_front(engine):
    replies = chat(engine, "quiero reservar la vendimia para el 18/12", "Ana")
    assert "solo de febrero a abril" in replies[0].text
    assert "¿Para qué fecha?" in replies[1].text


def test_visit_only_asked_about_is_not_chosen(engine):
    chat(engine, "quiero reservar para 2, ¿cuánto sale la degustación premium?")
    assert "visit" not in state(engine)["data"]


# --- storage ---------------------------------------------------------------------------
def test_older_database_gets_the_visit_column(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE booking_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, user_hash TEXT, channel TEXT, "
                  "name TEXT, visit_date TEXT, people INTEGER, phone TEXT, status TEXT, created_at TEXT)")
        c.execute("INSERT INTO booking_requests (name, visit_date, people) VALUES ('Ana', '2027-03-15', 2)")
    store = Store(path)
    Store(path)  # opening it twice must not try to add the column again
    store.add_booking("h", "console", "Eva", "2027-03-16", 1, "2615550101", visit="Visita clásica")
    assert [(b["name"], b["visit"]) for b in store.bookings()] == [("Ana", None), ("Eva", "Visita clásica")]
