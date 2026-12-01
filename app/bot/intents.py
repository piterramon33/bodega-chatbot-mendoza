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
