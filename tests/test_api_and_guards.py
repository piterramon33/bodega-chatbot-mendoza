"""The API path (real OpenAI SDK, mocked HTTP), no-invention guards and error handling."""
import json

import pytest
from openai import OpenAI

from app.bot import intents
from app.bot.engine import Engine
from app.config import Settings
from app.rag.answer import NO_SE, ApiLLM
from app.rag.embed import ApiEmbedder
from app.rag.retriever import Rag
from app.storage.db import Store

try:  # recent openai SDKs run on httpx2; older ones on httpx
    import httpx2 as hx
except ImportError:  # pragma: no cover
    import httpx as hx


def fake_openai(handler) -> OpenAI:
    return OpenAI(api_key="test", base_url="https://fake.local/v1",
                  http_client=hx.Client(transport=hx.MockTransport(handler)))


def test_api_embedder_uses_the_embeddings_endpoint():
    seen = {}

    def handler(request):
        body = json.loads(request.content)
        seen.update(path=request.url.path, body=body, auth=request.headers.get("authorization"))
        data = [{"object": "embedding", "index": i, "embedding": [float(i), 1.0]} for i in range(len(body["input"]))]
        return hx.Response(200, json={"object": "list", "data": data[::-1],  # out of order on purpose
                                      "model": body["model"], "usage": {"prompt_tokens": 2, "total_tokens": 2}})

    emb = ApiEmbedder("", "", "text-embedding-3-small", client=fake_openai(handler))
    assert emb.embed(["uno", "dos"]) == [[0.0, 1.0], [1.0, 1.0]]  # re-ordered by index
    assert seen["path"] == "/v1/embeddings"
    assert seen["body"]["model"] == "text-embedding-3-small"
    assert seen["body"]["input"] == ["uno", "dos"]
    assert seen["body"]["encoding_format"] == "float"
    assert seen["auth"] == "Bearer test"


def test_api_embedder_accepts_items_without_index():
    """Gemini's OpenAI-compatible endpoint omits "index": keep the response order."""
    def handler(request):
        body = json.loads(request.content)
        data = [{"object": "embedding", "embedding": [float(i)]} for i in range(len(body["input"]))]
        return hx.Response(200, json={"object": "list", "data": data, "model": body["model"]})

    emb = ApiEmbedder("", "", "gemini-embedding-2", client=fake_openai(handler))
    assert emb.embed(["a", "b", "c"]) == [[0.0], [1.0], [2.0]]


def test_api_llm_gets_the_grounding_prompt_and_its_answer_is_cited(rag):
    seen = {}

    def handler(request):
        body = json.loads(request.content)
        seen.update(path=request.url.path, body=body)
        return hx.Response(200, json={
            "id": "c1", "object": "chat.completion", "created": 0, "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": "El Malbec Reserva 2021 sale ARS 18.500 [1]."}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        })

    llm = ApiLLM("", "", "gpt-4o-mini", client=fake_openai(handler))
    ans = Rag(rag.settings, embedder=rag.embedder, llm=llm).answer("¿Cuánto sale el Malbec Reserva 2021?")

    assert seen["path"] == "/v1/chat/completions"
    system, user = seen["body"]["messages"]
    assert system["role"] == "system" and NO_SE in system["content"] and "rioplatense" in system["content"]
    assert "[1] (catalogo_vinos.md › Malbec Reserva 2021)" in user["content"]
    assert seen["body"]["temperature"] == 0
    assert seen["body"]["max_tokens"] == 1024
    assert "reasoning_effort" not in seen["body"]  # only sent when configured
    assert ans.resolved and ans.text == "El Malbec Reserva 2021 sale ARS 18.500."
    assert ans.sources == ["catalogo_vinos.md › Malbec Reserva 2021"]


def _chat_response(content):
    def handler(request):
        body = json.loads(request.content)
        handler.body = body
        return hx.Response(200, json={
            "id": "c1", "object": "chat.completion", "created": 0, "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "length", "message": {"role": "assistant", "content": content}}],
        })
    return handler


def test_reasoning_effort_is_forwarded_for_thinking_models(rag):
    handler = _chat_response("Sale ARS 18.500 [1].")
    llm = ApiLLM("", "", "gemini-3.8-flash", client=fake_openai(handler), reasoning_effort="low")
    llm("¿Cuánto sale el Malbec Reserva 2021?", rag.search("¿Cuánto sale el Malbec Reserva 2021?"))
    assert handler.body["reasoning_effort"] == "low"


def test_overloaded_model_falls_back_to_the_next_one(rag):
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body["model"])
        if body["model"] == "gemini-3.8-flash":
            return hx.Response(503, json={"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}})
        return _chat_response("Sale ARS 18.500 [1].")(request)

    client = OpenAI(api_key="test", base_url="https://fake.local/v1", max_retries=0,
                    http_client=hx.Client(transport=hx.MockTransport(handler)))
    llm = ApiLLM("", "", "gemini-3.8-flash", client=client, fallbacks=("gemini-3.5-flash-lite",))
    out = llm("¿Cuánto sale el Malbec Reserva 2021?", rag.search("¿Cuánto sale el Malbec Reserva 2021?"))
    assert out == "Sale ARS 18.500 [1]."
    assert calls == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]


def test_non_retryable_error_is_raised(rag):
    handler = lambda request: hx.Response(401, json={"error": {"message": "bad key"}})  # noqa: E731
    client = OpenAI(api_key="test", base_url="https://fake.local/v1", max_retries=0,
                    http_client=hx.Client(transport=hx.MockTransport(handler)))
    llm = ApiLLM("", "", "a", client=client, fallbacks=("b",))
    import openai
    with pytest.raises(openai.AuthenticationError):
        llm("x", rag.search("¿Cuánto sale el Malbec Reserva 2021?"))


def test_empty_answer_from_a_thinking_model_is_unresolved(rag):
    """If the model spends the whole budget thinking, content comes back empty: no answer, no invention."""
    llm = ApiLLM("", "", "gemini-3.8-flash", client=fake_openai(_chat_response(None)))
    assert not Rag(rag.settings, embedder=rag.embedder, llm=llm).answer("¿Cuánto sale el Malbec Reserva 2021?").resolved


def test_missing_api_key_gives_a_clear_error():
    with pytest.raises(RuntimeError, match="OFFLINE=1"):
        ApiEmbedder("https://api.openai.com/v1", "", "text-embedding-3-small")
    with pytest.raises(RuntimeError, match="OFFLINE=1"):
        ApiLLM("https://api.openai.com/v1", "", "gpt-4o-mini")


# --- no invented prices / products -------------------------------------------

@pytest.mark.parametrize("question", ["¿Cuánto sale el Syrah Reserva?", "¿Cuánto sale el Merlot?",
                                      "¿Cuánto sale la cata de quesos?"])
def test_products_not_in_the_catalogue_get_no_price(rag, question):
    ans = rag.answer(question)
    assert not ans.resolved, f"answered {ans.text!r} from {ans.sources}"


def test_policy_question_with_filler_words_is_answered(rag):
    ans = rag.answer("¿Necesito reserva para la visita?")
    assert ans.resolved and ans.files == ["politica_reservas.md"]


def test_real_product_with_shared_words_is_still_answered(rag):
    ans = rag.answer("¿Tienen Pinot Noir?")
    assert ans.resolved and "Pinot Noir" in ans.text


# --- error handling and intents ----------------------------------------------

def test_api_failure_still_replies(settings, rag):
    def boom(q, hits):
        raise ConnectionError("API down")

    eng = Engine(settings, Rag(settings, embedder=rag.embedder, llm=boom), Store(settings.db_path))
    reply = eng.handle("telegram", "1", "¿Cuánto sale el Malbec Reserva 2021?")
    assert reply.intent == "error"
    assert "problema técnico" in reply.text


@pytest.mark.parametrize("text,expected", [
    ("quiero reservar", True),
    ("Quisiera hacer una reserva para el sábado", True),
    ("¿Me hacés una reserva para 4?", True),
    ("¿Necesito reserva para la visita?", False),
    ("¿Cómo cancelo una reserva?", False),
    ("¿Cuál es la política de reservas?", False),
])
def test_wants_booking(text, expected):
    assert intents.wants_booking(text) is expected


def test_offline_ignores_min_score_from_env(monkeypatch):
    monkeypatch.setenv("OFFLINE", "1")
    monkeypatch.setenv("MIN_SCORE", "0.30")
    s = Settings.from_env()
    assert s.embed_model == "hash" and s.min_score == 0.15
