"""Rule-based intent detection on normalized text (lowercase, no accents).

Rules are enough here: the bot only has to tell apart "talk to a person",
"make a booking", short yes/no answers and everything else (which goes to RAG).
Keeping this out of the LLM makes the flows deterministic and testable.
"""
import re

from app.rag.text import normalize

_HUMAN = re.compile(
    r"\b(hablar|comunicar\w*|contactar\w*|pasa(me|rme|s|r)|deriva\w*|atiend\w+|atender)\b.*"
    r"\b(persona|humano|alguien|asesor\w*|operador\w*|agente|emplead\w+|encargad\w+|equipo|gente)\b"
    r"|\b(humano|operador|operadora|asesor|asesora)\b"
    r"|^/humano"
)
_BOOK = re.compile(
    r"^/reservar"
    r"|^(reservar|reserva|hacer una reserva|quiero reservar|una reserva)\W*$"
    r"|\b(quiero|quisiera|queremos|quisieramos|me gustaria|nos gustaria|necesito|podes|podrias|haceme|hacenos|"
    r"anotame|anotanos|agendame|agendanos)\b.{0,30}\breserv\w*"
    r"|\b(agendar|agendame|anotame)\b.{0,30}\b(visita|degustacion|almuerzo)"
    r"|\bhace(me|nos|s|rme|rnos)\b.{0,20}\breserv"
)
_BOOK_STRONG = re.compile(
    r"\b(quiero|quisiera|queremos|quisieramos|me gustaria|nos gustaria|anotame|anotanos|agendame|agendanos)\b"
    r"|\bhace(me|nos|s|r|rme|rnos)\b.{0,20}\breserv"
)
# Questions *about* bookings ("¿cómo cancelo una reserva?") must go to RAG, not start the flow.
_BOOK_INFO = re.compile(r"\b(cancel\w*|cambi\w*|modific\w*|politica|anticipacion|seña|sena|devolu\w*|hace falta)\b")
_CANCEL = re.compile(r"^(/cancelar|cancelar|cancela|cancelo|salir|basta|olvidalo|dejalo|dejala|no quiero)\b")
_YES = re.compile(r"^(si+|dale|ok|okay|okey|de una|bueno|claro|sip|obvio|confirmo|confirmar|correcto|perfecto|por favor|porfa)\b")
_NO = re.compile(r"^(no|nop|nah|negativo|para nada)\b")
_THANKS = re.compile(r"^(muchas )?(gracias|genial|buenisimo|joya|barbaro|perfecto gracias)\W*$")
_GREETING = re.compile(r"^(/start|/ayuda|hola|holis|buenas|buen dia|buenos dias|buenas tardes|buenas noches|hey|que tal)\W*$")
_QUESTION = re.compile(
    r"^(que|cual|cuales|cuanto|cuanta|cuantos|cuantas|como|donde|cuando|hay|tienen|se puede|puedo|aceptan|abren)\b"
)


# A booking request that also asks something: "quiero reservar para 4, ¿qué precio tiene?"
_INFO_IN_BOOKING = re.compile(
    r"\b(precios?|cuanto|cuanta|cuesta|cuestan|sale|salen|vale|valen|tarifas?|costo|incluye|"
    r"dura|duracion|horarios?|a que hora|que vinos|menu)\b"
)
_AVAILABILITY = re.compile(r"\b(disponib\w*|lugar(es)?|cupos?)\b")


_BOOKING_PART = re.compile(r"\b(reserv\w*|disponib\w*|lugar(es)?|cupos?|anot\w*|agend\w*)\b")
_SUBJECT = re.compile(
    r"\b(visitas?|degustacion\w*|almuerzo|vendimia|experiencias?|recorrido|menu|vinos?|malbec|"
    r"chardonnay|torrontes|cabernet|blend|rosado|espumante|botellas?)\b"
)


# "¿ya confirmaron mi reserva?", not "¿cómo cancelo mi reserva?"
_MY_BOOKING = re.compile(r"\b(mi|mis|nuestra|nuestras) (reservas?|solicitud(es)?)\b")
_STATUS = re.compile(
    r"\b(confirm\w*|rechaz\w*|aprob\w*|estado|como (va|viene|esta|quedo)|noticias?|novedad(es)?|pendientes?|paso con)\b"
)
_CONFIRMED = re.compile(r"\b(me|nos|ya) (la )?confirmaron\b")


def asks_booking_status(text: str) -> bool:
    n = normalize(text)
    return bool(_CONFIRMED.search(n) or (_MY_BOOKING.search(n) and _STATUS.search(n)))


def info_question(text: str) -> str:
    """The question inside a booking request, to search the docs with.

    "quiero una reserva para 4 personas, que precio tiene y para cuando tendria
    disponibilidad?" -> "¿que precio tiene cada visita?". Searching with the whole message
    finds the booking policy instead of the prices, and "¿qué precio tiene?" alone finds
    the wine prices: when booking, the price asked about is the visits'.
    """
    parts = [p.strip(" ¿?¡!.") for p in re.split(r"[,;]|\s+y\s+|\?", text)]
    keep = [p for p in parts if p and not _BOOKING_PART.search(normalize(p))]
    if not keep:
        return text
    question = ", ".join(keep)
    if not _SUBJECT.search(normalize(question)):
        question += " cada visita"
    return f"¿{question}?"


def asks_info_in_booking(text: str) -> bool:
    return bool(_INFO_IN_BOOKING.search(normalize(text)))


def request_part(text: str) -> str:
    """The booking request without its question: in "reservar para 2, ¿cuánto sale la premium?"
    the premium is asked about, not chosen. "" when the two cannot be told apart."""
    rest = re.sub(r"¿[^?]*\??", " ", text)
    return "" if "?" in rest or asks_info_in_booking(rest) else rest


def asks_availability(text: str) -> bool:
    return bool(_AVAILABILITY.search(normalize(text)))


def wants_human(text: str) -> bool:
    return bool(_HUMAN.search(normalize(text)))


def wants_booking(text: str) -> bool:
    n = normalize(text)
    if _BOOK_INFO.search(n):
        return False
    # "¿Necesito reserva para la visita?" is a question about the policy, not a request,
    # unless the user says it plainly ("¿me hacés una reserva?", "quiero reservar").
    if "?" in text and not _BOOK_STRONG.search(n):
        return False
    return bool(_BOOK.search(n))


def is_cancel(text: str) -> bool:
    return bool(_CANCEL.match(normalize(text).strip()))


def is_yes(text: str) -> bool:
    return bool(_YES.match(normalize(text).strip(" ¡!.")))


def is_no(text: str) -> bool:
    return bool(_NO.match(normalize(text).strip(" ¡!.")))


def is_thanks(text: str) -> bool:
    return bool(_THANKS.match(normalize(text).strip()))


def is_greeting(text: str) -> bool:
    return bool(_GREETING.match(normalize(text).strip(" ¡!")))


def looks_like_question(text: str) -> bool:
    n = normalize(text).strip(" ¿¡")
    return "?" in text or bool(_QUESTION.match(n))
