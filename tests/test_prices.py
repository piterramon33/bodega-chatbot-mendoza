"""A general price question gets every price in the docs, even when the model skips some."""
import pytest

from app.bot.engine import Engine
from app.rag.prices import asks_all_prices
from app.rag.retriever import Rag
from app.storage.db import Store
from tests.conftest import TODAY

ALL = ("12.000", "28.000", "35.000", "65.000")
SUMMARY = "Resumen de tarifas por persona"


def rag_saying(settings, make_text):
    """The real index with a scripted model; make_text gets the number of the summary chunk."""
    def llm(question, hits):
        n = next((i for i, h in enumerate(hits, 1) if h.chunk.section == SUMMARY), None)
        assert n, f"the price summary was not retrieved for {question!r}"
        return make_text(n)

    rag = Rag(settings, llm=llm)
    rag.ensure_index()
    return rag


def three_of_four(n):  # what Gemini really answered on 2026-12-26
    return ("La visita clásica sale ARS 12.000, la degustación premium cuesta ARS 28.000 "
            f"y la experiencia vendimia vale ARS 35.000 [{n}].")


@pytest.mark.parametrize("question,general", [
    ("¿que precio tiene cada visita?", True),
    ("que precio es por persona", True),
    ("¿Cuánto salen las visitas?", True),
    ("¿Cuáles son las tarifas?", True),
    ("¿Cuánto sale la degustación premium?", False),
    ("¿Cuál es la visita más barata?", False),
    ("¿Qué visita sale menos?", False),
    ("¿Cuánto sale el Malbec Reserva?", False),
    ("¿Qué visitas salen menos de 30.000?", False),
    ("¿Qué incluye cada visita?", False),
])
def test_only_general_price_questions_are_completed(question, general):
    assert asks_all_prices(question) is general


def test_skipped_price_is_added_from_the_docs(settings):
    ans = rag_saying(settings, three_of_four).answer("¿que precio tiene cada visita?")
    assert all(p in ans.text for p in ALL)
    assert ans.text.endswith("También: Almuerzo de pasos: ARS 65.000.")
    assert ans.sources == [f"visitas_y_tarifas.md › {SUMMARY}"]


def test_complete_answer_is_left_alone(settings):
    full = "Clásica 12.000, premium 28.000, vendimia 35.000 y almuerzo 65.000"
    ans = rag_saying(settings, lambda n: f"{full} [{n}].").answer("¿que precio tiene cada visita?")
    assert ans.text == full + "."


def test_booking_request_lists_every_price(settings):
    engine = Engine(settings, rag_saying(settings, three_of_four), Store(settings.db_path), today=lambda: TODAY)
    reply = engine.handle(
        "console", "u1",
        "quiero una reserva para 4 personas, que precio tiene y para cuando tendria disponibilidad?")
    assert all(p in reply.text for p in ALL)
    assert reply.intent == "reserva"
