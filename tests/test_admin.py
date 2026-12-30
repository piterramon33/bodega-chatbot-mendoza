"""Staff commands: who may use them, what they change, and how the customer finds out."""
import hashlib
import hmac
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.bot import admin, intents
from app.bot.engine import Engine
from app.main import create_app
from app.storage.db import Store
from scripts import telegram_polling as polling
from tests.conftest import TODAY
from tests.test_channels import FakeTelegram, FakeWhatsApp, tg_update, wa_payload
from tests.test_polling import ScriptedTelegram

STAFF, CUSTOMER = "900100200", "987654321"
BOOK = ["quiero reservar", "Ana Pérez", "la clásica", "15/03", "2", "2615550101", "sí"]


@pytest.fixture
def alerts():
    return []


@pytest.fixture
def engine(settings, rag, alerts):
    return Engine(settings, rag, Store(settings.db_path), today=lambda: TODAY, notifier=alerts.append)


def book(engine, user=CUSTOMER):
    for text in BOOK:
        reply = engine.handle("telegram", user, text)
    return reply.booking_id


def says(engine, text, user=CUSTOMER):
    """One customer message whose reply reaches them."""
    reply = engine.handle("telegram", user, text)
    engine.delivered(reply)
    return reply


def status(engine, booking_id=1):
    return engine.store.booking(booking_id)["status"]


# --- the commands --------------------------------------------------------------
def test_list_confirm_and_tell_the_customer_once(engine):
    book(engine)
    listing = admin.handle(engine.store, "/reservas")
    assert "#1 · Visita clásica · lunes 15 de marzo de 2027 · 2 personas · Ana Pérez · tel." in listing
    done = admin.handle(engine.store, "/confirmar 1 los esperamos 10:30")
    assert "quedó confirmada" in done and "«los esperamos 10:30»" in done
    first = says(engine, "¿Cuánto sale el Malbec Reserva 2021?").text
    assert first.startswith("✅ El equipo confirmó tu solicitud #1: Visita clásica")
    assert "«los esperamos 10:30»" in first and "18.500" in first  # the news, and still the answer
    assert "solicitud" not in says(engine, "¿Cuánto sale el Malbec Reserva 2021?").text
    assert "No hay solicitudes pendientes" in admin.handle(engine.store, "/reservas")
    assert "confirmada" in admin.handle(engine.store, "/reservas todas")


def test_reject_with_a_reason(engine):
    book(engine)
    admin.handle(engine.store, "/rechazar #1: ese día no hay lugar")
    text = says(engine, "hola").text
    assert text.startswith("❌ El equipo no pudo confirmar") and "«ese día no hay lugar»" in text


def test_decision_can_be_corrected_only_until_it_is_read(engine):
    book(engine)
    admin.handle(engine.store, "/confirmar 1")
    admin.handle(engine.store, "/rechazar 1")
    assert "no pudo confirmar" in says(engine, "hola").text
    assert "ya lo leyó" in admin.handle(engine.store, "/confirmar 1")
    assert status(engine) == "rechazada"


def test_news_are_repeated_until_a_reply_gets_through(engine):
    book(engine)
    admin.handle(engine.store, "/confirmar 1")
    lost = engine.handle("telegram", CUSTOMER, "hola")  # never delivered
    assert "confirmó" in lost.text
    assert "confirmó" in says(engine, "hola").text
    assert "confirmó" not in says(engine, "hola").text


def test_reading_an_old_decision_does_not_hide_the_new_one(engine):
    book(engine)
    admin.handle(engine.store, "/confirmar 1")
    reply = engine.handle("telegram", CUSTOMER, "hola")
    admin.handle(engine.store, "/rechazar 1")
    engine.delivered(reply)
    assert "no pudo confirmar" in says(engine, "hola").text


@pytest.mark.parametrize("text,expected", [
    ("/confirmar", "Me falta el número"), ("/rechazar mañana", "Me falta el número"),
    ("/confirmar 99", "No existe la solicitud #99"), ("/confirmar@demo_bot 1", "quedó confirmada"),
    ("/reservas@demo_bot", "Solicitudes pendientes (1)"),
])
def test_command_forms(engine, text, expected):
    book(engine)
    assert expected in admin.handle(engine.store, text)


@pytest.mark.parametrize("text", ["", "hola", "/reservar", "confirmar 1", "/confirmarlo 1", "quiero reservar"])
def test_other_text_is_not_a_command(engine, text):
    assert admin.handle(engine.store, text) is None


def test_long_list_fits_in_a_telegram_message(engine):
    for i in range(60):
        engine.store.add_booking("h", "telegram", "N" * 40, "2027-03-15", 2, "2615550101", visit="Visita clásica")
    text = admin.handle(engine.store, "/reservas")
    assert len(text) < 4096 and "y 40 más" in text


# --- the customer's side ---------------------------------------------------------
def test_staff_are_alerted_without_personal_data(engine, alerts):
    book(engine)
    (alert,) = alerts
    assert "#1: Visita clásica" in alert and "/confirmar 1" in alert
    assert "Ana" not in alert and "2615550101" not in alert


def test_customer_asks_for_the_status(engine):
    book(engine)
    assert "sigue PENDIENTE" in says(engine, "¿ya confirmaron mi reserva?").text
    admin.handle(engine.store, "/confirmar 1")
    reply = says(engine, "¿ya confirmaron mi reserva?")
    assert reply.text.count("#1") == 1 and "confirmó" in reply.text
    assert "está confirmada" in says(engine, "¿cómo va mi solicitud?").text


def test_another_customer_learns_nothing(engine):
    book(engine)
    admin.handle(engine.store, "/confirmar 1")
    assert "#1" not in says(engine, "hola", user="555").text
    assert says(engine, "¿ya confirmaron mi reserva?", user="555").intent != "estado_reserva"


@pytest.mark.parametrize("text,expected", [
    ("¿Ya me confirmaron?", True), ("quiero saber el estado de mi reserva", True),
    ("¿qué pasó con mi solicitud?", True), ("¿Cómo cancelo mi reserva?", False),
    ("quiero reservar", False), ("¿Confirman por teléfono?", False),
])
def test_asks_booking_status(text, expected):
    assert intents.asks_booking_status(text) is expected


# --- who is staff ------------------------------------------------------------------
def client_for(settings, engine, tg, wa=None):
    return TestClient(create_app(settings, engine=engine, telegram=tg, whatsapp=wa or FakeWhatsApp()))


def webhook(client, text, user, secret="s3cret"):
    client.post("/webhook/telegram", json=tg_update(text, user=int(user)),
                headers={"X-Telegram-Bot-Api-Secret-Token": secret})


def test_webhook_staff_chat_confirms_and_customer_is_told(settings, engine):
    book(engine)
    tg = FakeTelegram()
    with client_for(settings.with_(admin_chat_id=STAFF), engine, tg) as client:
        webhook(client, "/confirmar 1", STAFF)
        assert status(engine) == "confirmada"
        webhook(client, "hola", CUSTOMER)
        webhook(client, "hola", CUSTOMER)
    assert [("confirmó" in text) for chat, text in tg.sent if chat == CUSTOMER] == [True, False]


@pytest.mark.parametrize("admin_id,secret,sender", [
    (STAFF, "s3cret", CUSTOMER),  # someone else
    ("", "s3cret", STAFF),        # no staff chat configured
    (STAFF, "", STAFF),           # no webhook secret: the update could be forged
])
def test_webhook_ignores_commands_from_anyone_else(settings, engine, admin_id, secret, sender):
    book(engine)
    tg = FakeTelegram(secret)
    with client_for(settings.with_(admin_chat_id=admin_id), engine, tg) as client:
        webhook(client, "/confirmar 1", sender)
        webhook(client, "/reservas", sender)
    assert status(engine) == "pendiente"
    assert len(tg.sent) == 2 and not any("2615550101" in text for _, text in tg.sent)


def test_chat_endpoint_and_whatsapp_never_run_commands(settings, engine):
    book(engine)
    wa = FakeWhatsApp()
    body = json.dumps(wa_payload("/confirmar 1", phone=STAFF)).encode()
    signature = "sha256=" + hmac.new(b"appsecret", body, hashlib.sha256).hexdigest()
    with client_for(settings.with_(admin_chat_id=STAFF, chat_api_key="k"), engine, FakeTelegram(), wa) as client:
        r = client.post("/chat", json={"user_id": STAFF, "text": "/confirmar 1"}, headers={"X-API-Key": "k"})
        assert r.status_code == 200
        client.post("/webhook/whatsapp", content=body, headers={"X-Hub-Signature-256": signature})
    assert len(wa.sent) == 1 and status(engine) == "pendiente"


@pytest.mark.parametrize("sender,expected", [(STAFF, "confirmada"), (CUSTOMER, "pendiente")])
def test_polling_only_obeys_the_staff_chat(monkeypatch, settings, engine, capsys, sender, expected):
    book(engine)
    update = {"update_id": 1, "message": {"from": {"id": int(sender)}, "chat": {"id": int(sender)},
                                          "text": "/confirmar 1"}}
    tg = ScriptedTelegram(True, {"username": "demo_bot"}, [update], KeyboardInterrupt())
    monkeypatch.setattr(polling, "get_settings", lambda: settings.with_(admin_chat_id=STAFF))
    monkeypatch.setattr(polling, "build_telegram", lambda s: tg)
    monkeypatch.setattr(polling, "build_engine", lambda s, n: engine)
    with pytest.raises(KeyboardInterrupt):
        polling.main()
    assert len(tg.sent) == 1 and status(engine) == expected
    assert "Ana" not in capsys.readouterr().out


# --- storage --------------------------------------------------------------------------
def test_raw_user_id_is_not_stored_after_the_whole_cycle(engine, settings):
    book(engine)
    admin.handle(engine.store, "/confirmar 1 los esperamos")
    says(engine, "hola")
    assert engine.store.booking(1)["notified_at"]
    assert CUSTOMER.encode() not in settings.db_path.read_bytes()


def test_database_with_only_the_visit_column_is_upgraded(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE booking_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, user_hash TEXT, channel TEXT, "
                  "name TEXT, visit_date TEXT, people INTEGER, phone TEXT, status TEXT, created_at TEXT, visit TEXT)")
        c.execute("INSERT INTO booking_requests (user_hash, name, visit_date, people, phone, status) "
                  "VALUES ('h', 'Ana', '2027-03-15', 2, '2615550101', 'pendiente')")
    store = Store(path)
    assert "quedó confirmada: Ana · lunes 15" in admin.handle(store, "/confirmar 1")
    assert [b["id"] for b in store.untold_decisions("h")] == [1]
