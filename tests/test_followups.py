"""Short-term memory: follow-up questions are rewritten with the previous question before retrieval.

Offline there is no LLM to rewrite, so these tests inject a scripted rewriter and check the
plumbing: when it is called, with what, what gets searched, and when memory is dropped.
"""
import json
from datetime import datetime, timedelta, timezone

import pytest

from app.bot.engine import Engine
from app.rag.answer import ApiLLM
from app.rag.followup import REWRITE_PROMPT, clean_rewrite, looks_like_followup
from app.rag.retriever import Rag
from app.storage.db import Store, hash_user
from tests.conftest import TODAY
from tests.test_api_and_guards import fake_openai, hx  # hx: the httpx flavour the OpenAI SDK uses

USER = "555000111"
MALBEC = "¿Cuánto sale el Malbec Reserva 2021?"
T0 = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)


class ScriptedRewriter:
    """Returns a canned rewrite per follow-up and records every call."""

    def __init__(self, answers: dict[str, str] | None = None, fail: bool = False):
        self.answers = answers or {}
        self.fail = fail
        self.calls: list[tuple[str, str]] = []

    def __call__(self, question: str, previous: str) -> str:
        self.calls.append((question, previous))
        if self.fail:
            raise TimeoutError("LLM down")
        return self.answers.get(question, question)


class Clock:
    def __init__(self):
        self.t = T0

    def __call__(self):
        return self.t


@pytest.fixture
def clock():
    return Clock()


def make_engine(settings, rag, rewriter, clock):
    r = Rag(settings, embedder=rag.embedder, llm=rag.llm, rewriter=rewriter)
    return Engine(settings, r, Store(settings.db_path), today=lambda: TODAY, now=clock)


# --- which messages look like follow-ups ---------------------------------
@pytest.mark.parametrize("text", ["¿y el Chardonnay?", "¿Y cuánto dura?", "¿y los domingos?",
                                  "¿ese vino tiene stock?", "¿Y el de 2020?", "también para 6?"])
def test_followups_are_detected(text):
    assert looks_like_followup(text)


@pytest.mark.parametrize("text", [MALBEC, "¿A qué hora abren los sábados?",
                                  "¿Con cuánta anticipación puedo cancelar sin costo?"])
def test_standalone_questions_are_not_followups(text):
    assert not looks_like_followup(text)


# --- the engine uses the previous question ---------------------------------
def test_entity_swap_follow_up_is_rewritten_and_cited(settings, rag, clock):
    rw = ScriptedRewriter({"¿y el Chardonnay?": "¿Cuánto sale el Chardonnay Reserva 2023?"})
    engine = make_engine(settings, rag, rw, clock)
    first = engine.handle("telegram", USER, MALBEC)
    assert "18.500" in first.text and first.query == ""

    reply = engine.handle("telegram", USER, "¿y el Chardonnay?")
    assert rw.calls == [("¿y el Chardonnay?", MALBEC)]
    assert reply.query == "¿Cuánto sale el Chardonnay Reserva 2023?"
    assert reply.intent == "consulta"
    assert "17.200" in reply.text
    assert reply.sources == ("catalogo_vinos.md › Chardonnay Reserva 2023",)


def test_intent_swap_follow_up_finds_the_right_document(settings, rag, clock):
    # Without memory "¿y cuánto dura?" has nothing to search for; with it, the visit is found.
    # (Offline, the sentence picker may quote the price line of that section; the real LLM
    # picks the duration — that part is checked against Gemini, not here.)
    no_memory = make_engine(settings.with_(followup_minutes=0), rag, ScriptedRewriter(), clock)
    no_memory.handle("telegram", "u1", "¿Cuánto cuesta la visita clásica?")
    assert no_memory.handle("telegram", "u1", "¿y cuánto dura?").intent == "sin_respuesta"

    rw = ScriptedRewriter({"¿y cuánto dura?": "¿Qué duración tiene la visita clásica?"})
    engine = make_engine(settings, rag, rw, clock)
    engine.handle("telegram", "u2", "¿Cuánto cuesta la visita clásica?")
    reply = engine.handle("telegram", "u2", "¿y cuánto dura?")
    assert reply.intent == "consulta"
    assert reply.sources == ("visitas_y_tarifas.md › Visita clásica",)


def test_follow_ups_chain_on_the_rewritten_question(settings, rag, clock):
    rw = ScriptedRewriter({"¿y el Chardonnay?": "¿Cuánto sale el Chardonnay Reserva 2023?",
                           "¿y el Torrontés?": "¿Cuánto sale el Torrontés Línea Joven 2025?"})
    engine = make_engine(settings, rag, rw, clock)
    engine.handle("telegram", USER, MALBEC)
    engine.handle("telegram", USER, "¿y el Chardonnay?")
    reply = engine.handle("telegram", USER, "¿y el Torrontés?")
    assert rw.calls[-1] == ("¿y el Torrontés?", "¿Cuánto sale el Chardonnay Reserva 2023?")
    assert "8.900" in reply.text


def test_handoff_after_a_follow_up_records_what_it_meant(settings, rag, clock):
    rw = ScriptedRewriter({"¿y el de 2020?": "¿Tienen Syrah de 2020?"})
    engine = make_engine(settings, rag, rw, clock)
    engine.handle("telegram", USER, "¿Tienen Syrah?")  # first miss
    reply = engine.handle("telegram", USER, "¿y el de 2020?")  # second miss -> handoff
    assert reply.handoff
    (row,) = engine.store.handoffs()
    assert row["last_message"] == "¿y el de 2020? (→ ¿Tienen Syrah de 2020?)"


def test_an_unanswered_question_can_be_followed_up(settings, rag, clock):
    rw = ScriptedRewriter()
    engine = make_engine(settings, rag, rw, clock)
    assert engine.handle("telegram", USER, "¿Tienen Syrah?").intent == "sin_respuesta"
    engine.handle("telegram", USER, "¿y Malbec?")
    assert rw.calls == [("¿y Malbec?", "¿Tienen Syrah?")]


# --- when the rewriter is skipped ------------------------------------------
def test_standalone_question_skips_the_rewrite(settings, rag, clock):
    rw = ScriptedRewriter()
    engine = make_engine(settings, rag, rw, clock)
    engine.handle("telegram", USER, MALBEC)
    reply = engine.handle("telegram", USER, "¿A qué hora abren los sábados?")
    assert rw.calls == []
    assert reply.query == "" and "10:00" in reply.text


def test_first_message_has_nothing_to_follow(settings, rag, clock):
    rw = ScriptedRewriter()
    engine = make_engine(settings, rag, rw, clock)
    engine.handle("telegram", USER, "¿y el Chardonnay?")
    assert rw.calls == []


def test_memory_expires(settings, rag, clock):
    rw = ScriptedRewriter()
    engine = make_engine(settings, rag, rw, clock)
    engine.handle("telegram", USER, MALBEC)
    clock.t = T0 + timedelta(minutes=settings.followup_minutes + 1)
    engine.handle("telegram", USER, "¿y el Chardonnay?")
    assert rw.calls == []


def test_memory_can_be_turned_off(settings, rag, clock):
    rw = ScriptedRewriter()
    engine = make_engine(settings.with_(followup_minutes=0), rag, rw, clock)
    engine.handle("telegram", USER, MALBEC)
    engine.handle("telegram", USER, "¿y el Chardonnay?")
    assert rw.calls == []


@pytest.mark.parametrize("reset", ["hola", "quiero hablar con una persona", "quiero reservar una visita"])
def test_greeting_handoff_and_booking_start_from_scratch(settings, rag, clock, reset):
    rw = ScriptedRewriter()
    engine = make_engine(settings, rag, rw, clock)
    engine.handle("telegram", USER, MALBEC)
    engine.handle("telegram", USER, reset)
    if reset.startswith("quiero reservar"):
        engine.handle("telegram", USER, "cancelar")
    engine.handle("telegram", USER, "¿y el Chardonnay?")
    assert rw.calls == []


def test_users_do_not_share_memory(settings, rag, clock):
    rw = ScriptedRewriter()
    engine = make_engine(settings, rag, rw, clock)
    engine.handle("telegram", USER, MALBEC)
    engine.handle("telegram", "otro-usuario", "¿y el Chardonnay?")
    assert rw.calls == []


# --- failures and privacy ---------------------------------------------------
def test_rewriter_failure_falls_back_to_the_raw_question(settings, rag, clock):
    engine = make_engine(settings, rag, ScriptedRewriter(fail=True), clock)
    engine.handle("telegram", USER, MALBEC)
    reply = engine.handle("telegram", USER, "¿y el Chardonnay?")
    assert reply.intent != "error"
    assert reply.query == ""


def test_memory_keeps_only_the_last_question(settings, rag, clock):
    engine = make_engine(settings, rag, ScriptedRewriter(), clock)
    engine.handle("telegram", USER, MALBEC)
    conv = engine.store.get_conversation(hash_user(settings.user_id_secret, "telegram", USER), "telegram")
    assert conv.state == {"last_q": MALBEC, "last_q_at": T0.isoformat(timespec="seconds")}


@pytest.mark.parametrize("raw,expected", [
    ("¿Cuánto sale el Chardonnay?", "¿Cuánto sale el Chardonnay?"),
    ('"¿Cuánto sale el Chardonnay?"', "¿Cuánto sale el Chardonnay?"),
    ("Pregunta reescrita: ¿Cuánto sale el Chardonnay?", "¿Cuánto sale el Chardonnay?"),
    ("¿Cuánto sale el Chardonnay?\nSale ARS 17.200.", "¿y el Chardonnay?"),  # also answered: rejected
    ("", "¿y el Chardonnay?"),
    ("x" * 400, "¿y el Chardonnay?"),
])
def test_clean_rewrite(raw, expected):
    assert clean_rewrite(raw, "¿y el Chardonnay?") == expected


def test_api_rewrite_sends_both_questions_and_uses_fallbacks():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        if body["model"] == "main":
            return hx.Response(503, json={"error": {"message": "overloaded"}})
        return hx.Response(200, json={
            "id": "c1", "object": "chat.completion", "created": 0, "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": "¿Cuánto sale el Chardonnay?"}}],
        })

    llm = ApiLLM("", "", "main", client=fake_openai(handler), fallbacks=("backup",))
    assert llm.rewrite("¿y el Chardonnay?", MALBEC) == "¿Cuánto sale el Chardonnay?"
    models = [c["model"] for c in calls]  # the SDK itself retries "main" before we fall back
    assert set(models[:-1]) == {"main"} and models[-1] == "backup"
    system, user = calls[-1]["messages"]
    assert system["content"] == REWRITE_PROMPT
    assert user["content"] == f"Pregunta anterior: {MALBEC}\nMensaje nuevo: ¿y el Chardonnay?"
