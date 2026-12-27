"""Complete a price list the model left short.

Asked "¿qué precio tiene cada visita?", the model sometimes names three of the four prices it
was given, whatever the prompt says. The reply looks complete and is not, so this is checked in
code: prices missing from the answer are added word for word from the docs.
"""
from __future__ import annotations

import re

from .index import Hit
from .text import normalize, tokens

PRICE_LINE = re.compile(r"^- (?P<name>[^:\n]+): ARS (?P<price>\d[\d.]*\d)\.?\s*$", re.MULTILINE)
MIN_ITEMS = 3  # fewer priced lines than this is a section about one thing, not a price list
# A question made only of these words asks for the prices in general. Any other word
# ("premium", "barata", "vendimia") narrows it, and then a partial list is the right answer.
GENERAL = {"precio", "cuanto", "son", "visita", "persona", "experiencia", "lista"}
COMPARES = re.compile(r"\b(mas|menos|mayor|menor)\b")


def asks_all_prices(question: str) -> bool:
    words = set(tokens(question))
    return "precio" in words and words <= GENERAL and not COMPARES.search(normalize(question))


def missing_prices(question: str, answer: str, hits: list[Hit]) -> tuple[list[str], Hit | None]:
    """(["Almuerzo de pasos: ARS 65.000"], the price list they come from), or ([], None)."""
    if not asks_all_prices(question):
        return [], None
    said = {n.replace(".", "") for n in re.findall(r"\d[\d.]*\d", answer)}
    for hit in hits:
        items = PRICE_LINE.findall(hit.chunk.text)
        if len(items) < MIN_ITEMS:
            continue
        missing = [f"{name}: ARS {price}" for name, price in items if price.replace(".", "") not in said]
        if 0 < len(missing) < len(items):  # none said: the answer is about something else
            return missing, hit
    return [], None
