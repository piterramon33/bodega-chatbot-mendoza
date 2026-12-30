"""Channel layer: webhook security, payload parsing and the reply path, with a fake sender."""
import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from app.bot.engine import Engine
from app.channels.telegram import TelegramChannel
from app.channels.whatsapp import WhatsAppChannel
from app.main import create_app
from app.storage.db import Store, hash_user
from tests.conftest import TODAY


CHAT_KEY = "clave-de-prueba"
CHAT_HEADERS = {"X-API-Key": CHAT_KEY}


class FakeTelegram(TelegramChannel):
    def __init__(self, secret="s3cret"):
        super().__init__("123:ABC", secret)
        self.sent = []

    async def send(self, chat_id, text):
        self.sent.append((chat_id, text))


class FakeWhatsApp(WhatsAppChannel):
    def __init__(self, app_secret="appsecret"):
        super().__init__("token", "1111", "verify-me", app_secret)
        self.sent = []

    async def send(self, chat_id, text):
        self.sent.append((chat_id, text))


def tg_update(text="¿Cuánto sale el Malbec Reserva 2021?", user=42):
    return {"update_id": 1, "message": {"message_id": 7, "from": {"id": user, "first_name": "Test"},
                                        "chat": {"id": user, "type": "private"}, "date": 0, "text": text}}


def wa_payload(text="Hola", phone="5492610000000"):
    return {"object": "whatsapp_business_account", "entry": [{"id": "x", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"phone_number_id": "1111"},
        "contacts": [{"wa_id": phone, "profile": {"name": "Test"}}],
        "messages": [{"from": phone, "id": "wamid.1", "timestamp": "0", "type": "text", "text": {"body": text}}],
    }}]}]}


@pytest.fixture
def channels():
    return FakeTelegram(), FakeWhatsApp()


@pytest.fixture
def client(settings, rag, channels):
    tg, wa = channels
    settings = settings.with_(chat_api_key=CHAT_KEY)
    engine = Engine(settings, rag, Store(settings.db_path), today=lambda: TODAY)
    with TestClient(create_app(settings, engine=engine, telegram=tg, whatsapp=wa)) as c:
        yield c


# --- Telegram ----------------------------------------------------------------

def test_telegram_webhook_answers_through_the_channel(client, channels):
    tg, _ = channels
    r = client.post("/webhook/telegram", json=tg_update(), headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"})
    assert r.status_code == 200
    (chat_id, text), = tg.sent
    assert chat_id == "42"
    assert "18.500" in text and "catalogo_vinos.md" in text


@pytest.mark.parametrize("header", [None, "wrong"])
def test_telegram_webhook_rejects_bad_secret(client, channels, header):
    headers = {"X-Telegram-Bot-Api-Secret-Token": header} if header else {}
    r = client.post("/webhook/telegram", json=tg_update(), headers=headers)
    assert r.status_code == 401
    assert channels[0].sent == []


def test_telegram_non_text_message_gets_a_hint(client, channels):
    upd = tg_update()
    del upd["message"]["text"]
    upd["message"]["sticker"] = {"file_id": "x"}
    client.post("/webhook/telegram", json=upd, headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"})
    assert "No me llegó texto" in channels[0].sent[0][1]


def test_telegram_parse_ignores_updates_without_message():
    assert TelegramChannel("t").parse({"update_id": 1, "my_chat_member": {}}) == []


# --- WhatsApp ----------------------------------------------------------------

def sign(body: bytes, secret="appsecret") -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_whatsapp_verification_handshake(client):
    ok = client.get("/webhook/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me",
                                                 "hub.challenge": "12345"})
    assert ok.status_code == 200 and ok.text == "12345"
    bad = client.get("/webhook/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "nope",
                                                  "hub.challenge": "12345"})
    assert bad.status_code == 403


def test_whatsapp_webhook_answers_with_valid_signature(client, channels):
    _, wa = channels
    body = json.dumps(wa_payload("¿Cuánto cuesta la degustación premium?")).encode()
    r = client.post("/webhook/whatsapp", content=body,
                    headers={"Content-Type": "application/json", "X-Hub-Signature-256": sign(body)})
    assert r.status_code == 200
    (to, text), = wa.sent
    assert to == "5492610000000"
    assert "28.000" in text


def test_whatsapp_webhook_rejects_bad_signature(client, channels):
    body = json.dumps(wa_payload()).encode()
    r = client.post("/webhook/whatsapp", content=body,
                    headers={"Content-Type": "application/json", "X-Hub-Signature-256": "sha256=deadbeef"})
    assert r.status_code == 401
    assert channels[1].sent == []


def test_whatsapp_status_updates_are_ignored():
    payload = {"entry": [{"changes": [{"value": {"statuses": [{"status": "read"}]}}]}]}
    assert FakeWhatsApp().parse(payload) == []


# --- JSON endpoint and health --------------------------------------------------

def test_chat_endpoint_and_health(client):
    assert client.get("/health").json()["status"] == "ok"
    r = client.post("/chat", json={"user_id": "demo", "text": "quiero hablar con una persona"}, headers=CHAT_HEADERS).json()
    assert r["handoff"] is True and r["intent"] == "derivacion"


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": ""}, {"X-API-Key": "otra"}, {"X-API-Key": "ñ".encode()}])
def test_chat_rejects_a_missing_or_wrong_key(client, settings, headers):
    r = client.post("/chat", json={"user_id": "x", "text": "hola"}, headers=headers)
    assert r.status_code == 401 and CHAT_KEY not in r.text
    assert Store(settings.db_path).messages(hash_user(settings.user_id_secret, "api", "x")) == []


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": ""}, CHAT_HEADERS])
def test_chat_is_off_without_a_configured_key(settings, rag, channels, headers):
    engine = Engine(settings, rag, Store(settings.db_path))
    with TestClient(create_app(settings, engine=engine, telegram=channels[0], whatsapp=channels[1])) as c:
        assert c.post("/chat", json={"user_id": "x", "text": "hola"}, headers=headers).status_code == 404
        assert c.get("/health").status_code == 200


def test_same_user_on_two_channels_gets_two_conversations(client, settings):
    """Telegram user 42 and API user 42 hash to different identities: no state leaks across."""
    client.post("/chat", json={"user_id": "42", "text": "quiero reservar"}, headers=CHAT_HEADERS)
    store = Store(settings.db_path)
    api = store.get_conversation(hash_user(settings.user_id_secret, "api", "42"), "api")
    tg = store.get_conversation(hash_user(settings.user_id_secret, "telegram", "42"), "telegram")
    assert api.state.get("flow") == "booking"
    assert tg.state == {}
