"""Parsers and validators for the booking flow: name -> visit -> date -> people -> phone -> confirm.

Each parser returns (value, error_key). error_key is None when the value is valid,
otherwise a key of prompts.INVALID. No LLM involved, so the flow is fully testable.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from app.rag.text import normalize

STEPS = ["nombre", "visita", "fecha", "personas", "telefono", "confirmar"]

MONTHS = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7,
    "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
}
WEEKDAYS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MONTH_NAMES = [None, "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
               "septiembre", "octubre", "noviembre", "diciembre"]
NUMBER_WORDS = {
    "un": 1, "una": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7,
    "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15,
    "veinte": 20, "treinta": 30,
}
MIN_DAYS_AHEAD = 2  # "al menos 48 horas de anticipación" (politica_reservas.md)
MAX_DAYS_AHEAD = 365
CLOSED_WEEKDAYS = {6}  # Sunday: "Domingos no hay visitas" (horarios.md)
# "La bodega cierra el 1 de enero, el Viernes Santo, el 1 de mayo y el 25 de diciembre" (horarios.md)
CLOSED_DAYS = {(1, 1), (1, 5), (25, 12)}  # (day, month); Good Friday moves, see is_closed


def good_friday(year: int) -> date:
    """Two days before Easter Sunday (anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * k) // 451
    month, day = divmod(h + k - 7 * m + 114, 31)
    return date(year, month, day + 1) - timedelta(days=2)


def is_closed(d: date) -> bool:
    return (d.day, d.month) in CLOSED_DAYS or d == good_friday(d.year)


def parse_name(text: str) -> tuple[str | None, str | None]:
    t = re.sub(r"^\s*(me llamo|mi nombre es|soy|a nombre de)\s+", "", text.strip(), flags=re.I)
    t = re.sub(r"\s+", " ", t).strip(" .,!¡")
    letters = sum(ch.isalpha() for ch in t)
    if 2 <= len(t) <= 60 and letters >= 2 and re.fullmatch(r"[^\W\d_]+(?:[ '\-][^\W\d_]+)*", t):
        return " ".join(w[:1].upper() + w[1:] for w in t.split(" ")), None
    return None, "nombre"


def parse_date(text: str, today: date) -> tuple[date | None, str | None]:
    n = normalize(text).strip()
    d: date | None = None
    if re.search(r"\bpasado manana\b", n):
        d = today + timedelta(days=2)
    elif re.search(r"\bmanana\b", n):
        d = today + timedelta(days=1)
    elif re.search(r"\bhoy\b", n):
        d = today
    elif m := re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", n):
        d = _safe_date(int(m[1]), int(m[2]), int(m[3]))
    elif m := re.search(r"\b(\d{1,2})[/\-.](\d{1,2})(?:[/\-.](\d{2,4}))?\b", n):
        d = _with_year(int(m[1]), int(m[2]), m[3], today)
    elif m := re.search(r"\b(\d{1,2})\s+de\s+([a-z]+)(?:\s+(?:de|del)\s+(\d{4}))?", n):
        month = MONTHS.get(m[2])
        d = _with_year(int(m[1]), month, m[3], today) if month else None
    if d is None:
        return None, "fecha"
    if d < today:
        return None, "fecha_pasada"
    if d < today + timedelta(days=MIN_DAYS_AHEAD):
        return None, "fecha_anticipacion"
    if d > today + timedelta(days=MAX_DAYS_AHEAD):
        return None, "fecha_lejana"
    if d.weekday() in CLOSED_WEEKDAYS:
        return None, "fecha_domingo"
    if is_closed(d):
        return None, "fecha_cerrado"
    return d, None


def _safe_date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _with_year(day: int, month: int, year: str | None, today: date) -> date | None:
    if year:
        y = int(year)
        return _safe_date(y + 2000 if y < 100 else y, month, day)
    d = _safe_date(today.year, month, day)
    if d and d < today:  # "15/03" in December means next March
        d = _safe_date(today.year + 1, month, day)
    return d


def parse_people(text: str) -> tuple[int | None, str | None]:
    n = normalize(text)
    if m := re.search(r"\b(\d{1,3})\b", n):
        value = int(m[1])
    else:
        words = [NUMBER_WORDS[w] for w in re.findall(r"[a-z]+", n) if w in NUMBER_WORDS]
        value = words[0] if words else 0
    if value < 1:
        return None, "personas"
    return value, None


# --- details given up front ("quiero reservar para 4 personas el 21/12") ------------------
# Only anchored mentions count: "quiero UNA reserva" is not one person, and in
# "el 15/12 para 4" the 15 is a day. When in doubt nothing is taken and the flow asks.
_NUM = r"(\d{1,3}|" + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True)) + r")"
_PEOPLE_ANCHORED = re.compile(
    rf"\b{_NUM}\s+(personas?|adultos?|pax|invitados?)\b|\bsomos\s+{_NUM}\b|\bpara\s+{_NUM}\s*$"
)


def find_people(text: str) -> int | None:
    m = _PEOPLE_ANCHORED.search(normalize(text).strip(" ?!.¿¡"))
    if not m:
        return None
    raw = next(g for g in m.groups() if g and g not in {"persona", "personas", "adulto", "adultos",
                                                         "pax", "invitado", "invitados"})
    value = int(raw) if raw.isdigit() else NUMBER_WORDS[raw]
    return value if value >= 1 else None


def find_date(text: str, today: date) -> tuple[date | None, str | None]:
    """A date mentioned in passing: (date, None), (None, why it is not valid) or (None, None)."""
    d, error = parse_date(text, today)
    return (d, None) if d else (None, None if error == "fecha" else error)


def parse_phone(text: str) -> tuple[str | None, str | None]:
    t = text.strip()
    digits = re.sub(r"\D", "", t)
    if re.fullmatch(r"[+\d\s\-().]+", t) and 8 <= len(digits) <= 15:
        return ("+" if t.startswith("+") else "") + digits, None
    return None, "telefono"


def format_date(d: date) -> str:
    return f"{WEEKDAYS[d.weekday()]} {d.day} de {MONTH_NAMES[d.month]} de {d.year}"


def format_people(n: int) -> str:
    return "1 persona" if n == 1 else f"{n} personas"


def describe(row: dict) -> str:
    """A stored request in one line, without personal data."""
    parts = [row["visit"], format_date(date.fromisoformat(row["visit_date"])), format_people(row["people"])]
    return " · ".join(p for p in parts if p)
