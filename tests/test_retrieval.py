"""Retrieval: each question must be answered from, and cite, the right document."""
import pytest

from app.rag.answer import NO_SE, OfflineLLM
from app.rag.chunk import chunk, split_markdown
from app.rag.load import load
from app.rag.retriever import Rag
from app.rag.text import normalize, tokens
from app.config import ROOT

CASES = [
    # (question, expected file, expected section, text that must appear in the answer)
    ("¿Cuánto sale el Malbec Reserva 2021?", "catalogo_vinos.md", "Malbec Reserva 2021", "18.500"),
    ("¿Qué precio tiene el Torrontés?", "catalogo_vinos.md", "Torrontés Línea Joven 2025", "8.900"),
    ("¿A qué hora abren los sábados?", "horarios.md", "Horario de atención de la bodega y la tienda", "10:00"),
    ("¿Cuánto cuesta la degustación premium?", "visitas_y_tarifas.md", "Degustación premium", "28.000"),
    ("¿Con cuánta anticipación puedo cancelar sin costo?", "politica_reservas.md", "Cancelaciones y cambios", "24 horas"),
    ("¿Puedo ir con mi perro?", "preguntas_frecuentes.md", "¿Puedo ir con mi mascota?", "correa"),
    ("¿Dónde queda la bodega?", "horarios.md", "Ubicación y cómo llegar", "Luján de Cuyo"),
    ("¿Hay menú infantil?", "visitas_y_tarifas.md", "Menores de edad", "20.000"),
    ("¿Se puede ir con chicos?", "preguntas_frecuentes.md", "¿Se puede ir con chicos?", "bienvenidos"),
]


@pytest.mark.parametrize("question,file,section,needle", CASES)
def test_top_hit_is_the_right_section(rag: Rag, question, file, section, needle):
    hits = rag.search(question)
    assert hits, "nothing retrieved"
    assert hits[0].chunk.source == file
    assert hits[0].chunk.section == section


@pytest.mark.parametrize("question,file,section,needle", CASES)
def test_answer_cites_the_right_document(rag: Rag, question, file, section, needle):
    ans = rag.answer(question)
    assert ans.resolved
    assert ans.files[0] == file
    assert any(src.startswith(f"{file} › ") for src in ans.sources)
    assert needle.lower() in ans.text.lower()
    assert "[" not in ans.text  # citation markers are stripped for the user


@pytest.mark.parametrize(
    "question",
    ["¿Cuál es la capital de Francia?", "Recomendame una película de terror", "¿Quién ganó el mundial?"],
)
def test_out_of_scope_is_not_resolved(rag: Rag, question):
    ans = rag.answer(question)
    assert not ans.resolved
    assert ans.text == ""


def test_answer_without_citation_is_rejected(rag: Rag):
    """If the model answers without citing a passage, the answer is treated as unsupported."""
    hallucinating = Rag(rag.settings, embedder=rag.embedder, llm=lambda q, hits: "Sale ARS 5.000, re barato.")
    assert not hallucinating.answer("¿Cuánto sale el Malbec Reserva 2021?").resolved


def test_no_se_sentinel_is_not_resolved(rag: Rag):
    refuses = Rag(rag.settings, embedder=rag.embedder, llm=lambda q, hits: NO_SE)
    assert not refuses.answer("¿Cuánto sale el Malbec Reserva 2021?").resolved


@pytest.mark.parametrize("raw,expected", [
    ("¡Hola! Sí, hay wifi gratuito [1].", "Sí, hay wifi gratuito."),
    ("Hola, sí, hay wifi gratuito [1].", "Sí, hay wifi gratuito."),
    ("¡Buenas! El Malbec sale ARS 18.500 [1].", "El Malbec sale ARS 18.500."),
    ("Hay wifi gratuito [1].", "Hay wifi gratuito."),  # no greeting: untouched
    ("Hay wifi gratuito [1, 2].", "Hay wifi gratuito."),  # grouped citation
    ("Sale ARS 28.000 [1], [2], y hay wifi [1],.", "Sale ARS 28.000, y hay wifi."),  # no stray commas
    ("Holanda no figura, pero hay wifi [1].", "Holanda no figura, pero hay wifi."),  # not a greeting
])
def test_greeting_is_removed_mid_conversation(rag: Rag, raw, expected):
    """The welcome message already greets; a "¡Hola!" before every answer sounds robotic."""
    greeter = Rag(rag.settings, embedder=rag.embedder, llm=lambda q, hits: raw)
    ans = greeter.answer("¿Hay wifi?")
    assert ans.resolved and ans.text == expected


def test_citation_out_of_range_is_ignored(rag: Rag):
    bogus = Rag(rag.settings, embedder=rag.embedder, llm=lambda q, hits: "Algo [99]")
    assert not bogus.answer("¿Cuánto sale el Malbec Reserva 2021?").resolved


def test_markdown_chunks_follow_headings():
    pages = load(ROOT / "docs")
    chunks = chunk(pages)
    malbec = [c for c in chunks if c.section == "Malbec Reserva 2021"]
    assert len(malbec) == 1
    assert "18.500" in malbec[0].text  # the wine and its price stay together
    assert malbec[0].label == "catalogo_vinos.md › Malbec Reserva 2021"


def test_split_markdown_sections_and_notes():
    title, sections = split_markdown("# Doc\n> nota para humanos\nintro\n## A\nuno\n## B\ndos")
    assert title == "Doc"
    # ">" notes are dropped; text before the first "##" is filed under the title
    assert sections == [("Doc", "intro"), ("A", "uno"), ("B", "dos")]


def test_spanish_normalization():
    assert normalize("Torrontés Línea Ñandú") == "torrontes linea nandu"
    assert tokens("¿Cuánto sale la visita?") == ["cuanto", "precio", "visita"]


def test_offline_llm_returns_sentinel_without_overlap(rag: Rag):
    hits = rag.search("¿Cuánto sale el Malbec Reserva 2021?")
    assert OfflineLLM()("zzz qqq", hits) == NO_SE
