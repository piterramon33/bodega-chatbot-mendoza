"""Long polling script: it must survive a network that is down when the bot starts."""
import httpx
import openai
import pytest

from app.channels.telegram import TelegramChannel
from scripts import telegram_polling as polling

TOKEN = "123:SECRET"
URL = f"https://api.telegram.org/bot{TOKEN}/getMe"


def down(url=URL):
    return httpx.ConnectError(f"[Errno 11001] getaddrinfo failed {url}")


def status(code):
    request = httpx.Request("POST", URL)
    return httpx.HTTPStatusError(f"{code} for url {URL}", request=request, response=httpx.Response(code, request=request))


class ScriptedTelegram(TelegramChannel):
    """call() plays back a list of results; exceptions are raised."""

    def __init__(self, *results):
        super().__init__(TOKEN)
        self.results = list(results)
        self.calls = []
        self.sent = []

    def call(self, method, **params):
        self.calls.append(method)
        result = self.results.pop(0)
        if isinstance(result, BaseException):
            raise result
        return {"result": result}

    def send_sync(self, chat_id, text):
        self.sent.append((chat_id, text))


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    slept = []
    monkeypatch.setattr(polling.time, "sleep", slept.append)
    return slept


def test_startup_waits_for_the_network(waits, capsys):
    tg = ScriptedTelegram(down(), down(), True, status(502), {"username": "demo_bot"})
    assert polling.connect(tg) == "demo_bot"
    assert tg.calls == ["deleteWebhook"] * 3 + ["getMe"] * 2
    assert waits == [polling.RETRY_SECONDS] * 3
    out = capsys.readouterr().out
    assert out.count("retrying in") == 3
    assert TOKEN not in out


@pytest.mark.parametrize("code", [401, 404])
def test_rejected_token_stops_with_a_clear_message(code, waits):
    with pytest.raises(SystemExit) as e:
        polling.connect(ScriptedTelegram(status(code)))
    assert "TELEGRAM_BOT_TOKEN" in str(e.value)
    assert TOKEN not in str(e.value)
    assert waits == []


def test_index_build_waits_for_the_embeddings_api(waits):
    attempts = [openai.APIConnectionError(request=httpx.Request("POST", "https://example.test")), "engine"]

    def build():
        result = attempts.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    assert polling.retry(build, "index", TOKEN) == "engine"
    assert waits == [polling.RETRY_SECONDS]


def test_other_errors_are_not_hidden(waits):
    def build():
        raise RuntimeError("Falta LLM_API_KEY en .env")

    with pytest.raises(RuntimeError, match="LLM_API_KEY"):
        polling.retry(build, "index", TOKEN)
    assert waits == []


def test_main_starts_offline_and_then_answers(monkeypatch, settings, rag, capsys):
    """The whole script: no network at first, then one message arrives and gets its answer."""
    from app.bot.engine import Engine
    from app.storage.db import Store

    update = {"update_id": 1, "message": {"from": {"id": 42}, "chat": {"id": 42},
                                          "text": "¿Cuánto sale el Malbec Reserva 2021?"}}
    tg = ScriptedTelegram(down(), True, {"username": "demo_bot"}, down(), [update], KeyboardInterrupt())
    monkeypatch.setattr(polling, "get_settings", lambda: settings)
    monkeypatch.setattr(polling, "build_telegram", lambda s: tg)
    monkeypatch.setattr(polling, "build_engine", lambda s, n: Engine(settings, rag, Store(settings.db_path)))
    with pytest.raises(KeyboardInterrupt):
        polling.main()
    (chat_id, text), = tg.sent
    assert chat_id == "42" and "18.500" in text
    assert "Polling as @demo_bot" in capsys.readouterr().out
