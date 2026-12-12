"""Follow-up questions: turn "¿y el Chardonnay?" into a question that stands on its own.

Retrieval only sees the current message, so "¿y cuánto dura?" after asking about the premium
tasting would search for "dura" and find nothing. Before retrieving, a follow-up is rewritten
with the previous question as context ("¿Cuánto dura la degustación premium?").

The rewrite only changes the *search query*. The answer is still written from the retrieved
fragments alone and must cite them: earlier bot replies are never shown to the answer model,
so it cannot repeat an old price under an unrelated citation.
"""
from __future__ import annotations

import re
from typing import Protocol

from .text import normalize, tokens

REWRITE_PROMPT = """Reescribís mensajes de clientes de una bodega para que se entiendan sin la conversación previa.
Te paso la pregunta anterior del cliente y su mensaje nuevo.

Reglas:
- Si el mensaje nuevo depende de la pregunta anterior (por ejemplo "¿y el de 2020?", "¿y cuánto dura?", "¿y los domingos?"), reescribilo como una pregunta completa, tomando de la anterior solo lo que falta (el vino, la visita, el día).
- Si el mensaje nuevo ya se entiende solo o habla de otro tema, devolvelo exactamente igual.
- No respondas la pregunta, no agregues datos ni supongas nada que no esté en los dos mensajes.
- Respondé solo con la pregunta, en una línea."""

# A follow-up usually starts with "y…", points back ("ese", "el mismo") or is very short.
_STARTS = re.compile(r"^\W*(y|e|tambien|entonces|pero|ah|che)\b")
_POINTS_BACK = re.compile(
    r"\b(ese|esa|eso|esos|esas|este|esta|esto|estos|estas|aquel|aquella|mismo|misma|otro|otra|"
    r"el de|la de|los de|las de|ahi|alli)\b"
)
MAX_SHORT_TOKENS = 2  # content words, after stopwords; "¿y los domingos?" has one


class Rewriter(Protocol):
    def __call__(self, question: str, previous: str) -> str: ...


def looks_like_followup(question: str) -> bool:
    """Cheap check so standalone questions skip the extra LLM call."""
    q = normalize(question)
    return bool(_STARTS.search(q) or _POINTS_BACK.search(q) or len(tokens(question)) <= MAX_SHORT_TOKENS)


def rewrite_messages(question: str, previous: str) -> list[dict]:
    return [
        {"role": "system", "content": REWRITE_PROMPT},
        {"role": "user", "content": f"Pregunta anterior: {previous}\nMensaje nuevo: {question}"},
    ]


def clean_rewrite(raw: str, original: str) -> str:
    """Keep the model's rewrite only if it looks like a single question; otherwise the original."""
    lines = [ln.strip() for ln in (raw or "").splitlines() if ln.strip()]
    if len(lines) != 1:
        return original
    out = re.sub(r"^(pregunta|mensaje)( reescrit[ao]| nuevo)?\s*:\s*", "", lines[0], flags=re.I)
    out = out.strip(" \"'«»`")
    if not out or len(out) > 300:
        return original
    return out
