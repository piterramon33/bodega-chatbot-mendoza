"""The visits that can be booked: names, prices and seasons, read from the docs.

They come from the price list in /docs ("- Experiencia vendimia (de febrero a abril): ARS 35.000."),
so the booking flow and the answers can never disagree, and adding a visit is a docs edit.
Without a price list there is nothing to choose from and the flow skips the question.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.rag.chunk import split_markdown
from app.rag.load import load
from app.rag.prices import MIN_ITEMS, PRICE_LINE
from app.rag.text import STOP, normalize

from .booking import MONTHS

GENERIC = {"visita", "experiencia"}  # words that do not tell one visit from another
_SEASON = re.compile(r"\s*\((de ([a-z]+) a ([a-z]+))\)$")
_OPTION = re.compile(r"^(?:la |el |opcion |numero |n )*(\d{1,2})$")


@dataclass(frozen=True)
class Visit:
    name: str
    price: int  # ARS per person
    season: str = ""  # "de febrero a abril", or "" when offered all year
    months: tuple[int, ...] = ()

    @property
    def label(self) -> str:
        season = f" ({self.season})" if self.season else ""
        return f"{self.name}{season}: ARS {format_price(self.price)}"

    @property
    def stems(self) -> set[str]:
        """"Visita clásica" -> {"clasic"}: enough to match "la clásica" or "el clásico"."""
        words = re.findall(r"[a-z]+", normalize(self.name))
        return {w[:6] for w in words if w not in GENERIC and w not in STOP}

    def open_on(self, d: date) -> bool:
        return not self.months or d.month in self.months


def format_price(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def load_visits(docs_dir: str | Path) -> list[Visit]:
    for page in load(docs_dir):
        if not page.source.lower().endswith(".md"):
            continue
        for _, body in split_markdown(page.text)[1]:
            items = PRICE_LINE.findall(body)
            if len(items) >= MIN_ITEMS:
                return [_visit(name, price) for name, price in items]
    return []


def _visit(name: str, price: str) -> Visit:
    value = int(price.replace(".", ""))
    m = _SEASON.search(normalize(name))
    if not m or m[2] not in MONTHS or m[3] not in MONTHS:
        return Visit(name, value)
    first, last = MONTHS[m[2]], MONTHS[m[3]]
    months = tuple((first - 1 + i) % 12 + 1 for i in range((last - first) % 12 + 1))  # "de noviembre a marzo" too
    return Visit(name[: name.rindex("(")].strip(), value, m[1], months)


def match_visit(text: str, visits: list[Visit]) -> Visit | None:
    """The one visit the text names. None when it names none, or more than one."""
    words = re.findall(r"[a-z]+", normalize(text))
    found = [v for v in visits if any(w.startswith(s) for w in words for s in v.stems)]
    return found[0] if len(found) == 1 else None


def parse_visit(text: str, visits: list[Visit]) -> tuple[Visit | None, str | None]:
    """An answer to "¿qué visita querés?": its number in the list or its name."""
    if m := _OPTION.match(normalize(text).strip(" .!")):
        i = int(m[1])
        return (visits[i - 1], None) if 1 <= i <= len(visits) else (None, "visita")
    visit = match_visit(text, visits)
    return (visit, None) if visit else (None, "visita")
