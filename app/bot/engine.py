"""The conversation engine: one message in, one reply out, whatever the channel.

Routing order for each message:
  1. greeting / empty text
  2. explicit request for a person            -> handoff
  3. active booking flow                      -> next booking step
  4. answer to "¿te paso con una persona?"    -> handoff or carry on
  5. "¿ya confirmaron mi reserva?"            -> status of the user's own requests
  6. booking intent                           -> start booking flow
  7. thanks
  8. anything else                            -> RAG over /docs
     (after MAX_UNRESOLVED answers in a row without an answer -> handoff)

When the staff confirms or rejects a request (see admin.py), the user is told at the top of
the next reply, whatever it is about: there is no stored chat ID to write to them first.

Short-term memory: the last question searched (already made standalone) is kept in the
conversation state for FOLLOWUP_MINUTES, so "¿y el Chardonnay?" after a Malbec price is
rewritten before retrieval (see app/rag/followup.py). Only that question is kept, never the
bot's replies or booking data. A greeting, a handoff or a booking flow starts from scratch,
and side questions asked in the middle of a booking are answered on their own.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Callable

from app.rag.retriever import Rag, RagAnswer
from app.storage.db import Conversation, Store, hash_user

from . import booking, intents
from . import prompts as P
from . import visits as V

Notifier = Callable[[str], None]
log = logging.getLogger("bodega")


@dataclass
class Reply:
    text: str
    intent: str
    handoff: bool = False
    booking_id: int | None = None
    sources: tuple[str, ...] = ()
    query: str = ""  # what was searched, when it differs from the message (a rewritten follow-up)
    told: tuple[tuple[int, str], ...] = ()  # (booking id, status) of the decisions this reply announces


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Engine:
    def __init__(
        self,
        settings,
        rag: Rag,
        store: Store,
        today: Callable[[], date] = date.today,
        notifier: Notifier | None = None,
        now: Callable[[], datetime] = _utc_now,
    ):
        self.settings = settings
        self.rag = rag
        self.store = store
        self.today = today
        self.notifier = notifier
        self.now = now
        self.visits = V.load_visits(settings.docs_dir)

    # --- entry point ----------------------------------------------------
    def handle(self, channel: str, user_id: str | int, text: str) -> Reply:
        user_hash = hash_user(self.settings.user_id_secret, channel, user_id)
        conv = self.store.get_conversation(user_hash, channel)
        text = (text or "").strip()
        decisions = self.store.untold_decisions(user_hash)
        self.store.log(user_hash, channel, "user", text)
        try:
            reply = self._route(conv, text)
        except Exception:  # LLM/embedding API down, timeout...: the user still gets an answer
            log.exception("engine error")
            reply = Reply(P.TECH_ERROR, "error")
        if decisions:
            reply.text = "\n\n".join(t for t in [*map(self._notice, decisions), reply.text] if t)
            reply.told = tuple((b["id"], b["status"]) for b in decisions)
        self.store.save_conversation(conv)
        self.store.log(user_hash, channel, "bot", reply.text, reply.intent)
        return reply

    def delivered(self, reply: Reply) -> None:
        """Call it once the reply was sent: until then its booking news are repeated, not lost."""
        for booking_id, status in reply.told:
            self.store.mark_told(booking_id, status)

    @staticmethod
    def _notice(b: dict) -> str:
        note = P.NOTICE_NOTE.format(note=b["note"]) if b["note"] else ""
        return P.NOTICE[b["status"]].format(id=b["id"], details=booking.describe(b)) + note

    def _booking_status(self, conv: Conversation) -> Reply | None:
        """The user's latest requests; None when there are none, so the docs answer instead."""
        rows = self.store.user_bookings(conv.user_hash)
        if not rows:
            return None
        # decisions not told yet are already announced on top of this reply
        lines = [P.STATUS[b["status"]].format(id=b["id"], details=booking.describe(b))
                 for b in rows[-3:] if b["status"] == "pendiente" or b["notified_at"]]
        return Reply("\n".join(lines), "estado_reserva")

    def _route(self, conv: Conversation, text: str) -> Reply:
        st = conv.state
        if not text:
            return Reply(P.EMPTY, "vacio")
        if intents.is_greeting(text):
            conv.state = {}
            return Reply(P.WELCOME, "saludo")
        if intents.wants_human(text):
            return self._handoff(conv, "pedido", text, P.HANDOFF_REQUESTED)
        if st.get("flow") == "booking":
            return self._booking_step(conv, text)
        if st.pop("offered_handoff", False):
            if intents.is_yes(text):
                return self._handoff(conv, "sin_resolver", text, P.HANDOFF_REQUESTED)
            if intents.is_no(text):
                return Reply(P.DECLINED_HANDOFF, "rechaza_derivacion")
        if intents.asks_booking_status(text) and (status := self._booking_status(conv)):
            return status
        if intents.wants_booking(text):
            return self._start_booking(conv, text)
        if intents.is_thanks(text):
            return Reply(P.THANKS, "gracias")
        return self._answer(conv, text)

    # --- RAG answers and handoff ----------------------------------------
    def _answer(self, conv: Conversation, text: str) -> Reply:
        ans = self.rag.answer(text, previous=self._previous_question(conv))
        query = ans.query if ans.query != text else ""
        # Remember it even when unresolved: "¿Tienen Syrah?" -> "¿y Malbec?" is still a follow-up.
        conv.state["last_q"] = ans.query or text
        conv.state["last_q_at"] = self.now().isoformat(timespec="seconds")
        if ans.resolved:
            conv.unresolved = 0
            return Reply(self._with_sources(ans), "consulta", sources=tuple(ans.sources), query=query)
        conv.unresolved += 1
        if conv.unresolved >= self.settings.max_unresolved:
            # staff see what "¿y el de 2020?" meant, not just the bare follow-up
            last = f"{text} (→ {query})" if query else text
            return self._handoff(conv, "sin_resolver", last, P.HANDOFF_UNRESOLVED)
        conv.state["offered_handoff"] = True
        return Reply(P.NOT_FOUND, "sin_respuesta", query=query)

    def _previous_question(self, conv: Conversation) -> str | None:
        """The last question searched, if it was recent enough to be followed up on."""
        prev, at = conv.state.get("last_q"), conv.state.get("last_q_at")
        if not prev or not at or self.settings.followup_minutes <= 0:
            return None
        try:
            age = self.now() - datetime.fromisoformat(at)
        except (TypeError, ValueError):
            return None
        return prev if age <= timedelta(minutes=self.settings.followup_minutes) else None

    @staticmethod
    def _with_sources(ans: RagAnswer) -> str:
        return f"{ans.text}\n\n{P.SOURCE_LINE.format(sources='; '.join(ans.sources))}"

    def _handoff(self, conv: Conversation, reason: str, text: str, message: str) -> Reply:
        hid = self.store.add_handoff(conv.user_hash, conv.channel, reason, text)
        conv.state = {}
        conv.unresolved = 0
        self._alert(P.ADMIN_ALERT.format(
            id=hid, reason=reason, channel=conv.channel, user=conv.user_hash[:10], text=text[:300]
        ))
        return Reply(message, "derivacion", handoff=True)

    def _alert(self, text: str) -> None:
        if self.notifier:
            try:
                self.notifier(text)
            except Exception:  # an alert failure must never break the user's reply
                pass

    # --- booking flow ---------------------------------------------------
    def _start_booking(self, conv: Conversation, text: str) -> Reply:
        """Start the flow, keeping what the first message already said.

        "quiero una reserva para 4 personas, ¿qué precio tiene y para cuándo hay
        disponibilidad?" -> answer the price from the docs, say that availability is
        confirmed by the team, note the 4 people, then ask for the first missing field.
        A visit named outside the question ("reservar la premium para 2") is noted too.
        """
        data: dict = {}
        people = booking.find_people(text)
        if people and people > self.settings.max_group:
            msg = P.HANDOFF_BIG_GROUP.format(max_group=self.settings.max_group)
            return self._handoff(conv, "grupo_grande", text, msg)
        noted = []
        visit = V.match_visit(intents.request_part(text), self.visits)
        if visit:
            data["visit"] = visit.name
            noted.append(visit.name)
        if people:
            data["people"] = people
            noted.append(booking.format_people(people))
        visit_date, date_error = booking.find_date(text, self.today())
        date_hint = P.INVALID[date_error] if date_error else ""
        if visit and visit_date and not visit.open_on(visit_date):
            visit_date, date_hint = None, self._season_hint(visit).strip()
        if visit_date:
            data["date"] = visit_date.isoformat()
            noted.append(booking.format_date(visit_date))
        conv.state = {"flow": "booking", "step": "nombre", "data": data}

        before, sources = [], ()
        if intents.asks_info_in_booking(text):
            # like a side question: single-turn, does not count towards the handoff limit
            ans = self.rag.answer(intents.info_question(text))
            if ans.resolved:
                before.append(self._with_sources(ans))
                sources = tuple(ans.sources)
        if intents.asks_availability(text):
            before.append(P.AVAILABILITY)
        start = P.BOOKING_INTRO
        if noted:
            start += P.BOOKING_NOTED.format(details=" · ".join(noted))
        if date_hint:
            start += P.BOOKING_BAD_DATE.format(hint=date_hint)
        start += P.BOOKING_FIRST
        return Reply("\n\n".join([*before, start]), "reserva", sources=sources)

    def _ask(self, step: str) -> str:
        if step != "visita":
            return P.ASK[step]
        options = "\n".join(f"{i}. {v.label}" for i, v in enumerate(self.visits, 1))
        return P.ASK[step].format(options=options)

    def _visit(self, data: dict) -> V.Visit | None:
        return next((v for v in self.visits if v.name == data.get("visit")), None)

    @staticmethod
    def _season_hint(visit: V.Visit) -> str:
        return P.OUT_OF_SEASON.format(visit=visit.name, season=visit.season)

    def _next_step(self, conv: Conversation, prefix: str = "") -> Reply:
        """Ask for the first field still missing; with everything filled in, show the summary."""
        st, data = conv.state, conv.state["data"]
        visit = self._visit(data)
        if visit and "date" in data and not visit.open_on(date.fromisoformat(data["date"])):
            del data["date"]
            prefix += self._season_hint(visit)
        fields = [("nombre", "name"), ("visita", "visit"), ("fecha", "date"), ("personas", "people"),
                  ("telefono", "phone")]
        for step, key in fields:
            if key not in data and (step != "visita" or self.visits):
                st["step"] = step
                return Reply(prefix + self._ask(step), "reserva")
        st["step"] = "confirmar"
        summary = P.SUMMARY.format(
            name=data["name"],
            visit=f"{data['visit']} · " if data.get("visit") else "",
            date=booking.format_date(date.fromisoformat(data["date"])),
            people=booking.format_people(data["people"]),
            phone=data["phone"],
        )
        if visit:
            price = P.PRICE_ONE if data["people"] == 1 else P.PRICE_TOTAL
            summary += price.format(price=V.format_price(visit.price),
                                    total=V.format_price(visit.price * data["people"]))
        return Reply(f"{prefix}{summary} {P.ASK['confirmar']}", "reserva")

    def _booking_step(self, conv: Conversation, text: str) -> Reply:
        st = conv.state
        step, data = st["step"], st["data"]
        if intents.is_cancel(text):
            conv.state = {}
            return Reply(P.BOOKING_CANCELLED, "reserva_cancelada")
        if intents.wants_booking(text):
            return Reply(P.ALREADY_BOOKING + self._ask(step), "reserva")
        if step in ("nombre", "visita") and intents.looks_like_question(text):
            # "cuanto sale la visita" would otherwise pass as a (strange) name, and
            # "cuanto dura la premium" as choosing the premium one
            return self._invalid(text, step, step)

        if step == "confirmar":
            if intents.is_yes(text):
                bid = self.store.add_booking(
                    conv.user_hash, conv.channel, data["name"], data["date"], data["people"], data["phone"],
                    visit=data.get("visit"),
                )
                conv.state = {}
                self._alert(P.BOOKING_ALERT.format(id=bid, details=booking.describe(self.store.booking(bid))))
                return Reply(P.BOOKING_DONE.format(id=bid), "reserva_pendiente", booking_id=bid)
            if intents.is_no(text):
                conv.state = {}
                return Reply(P.BOOKING_DISCARDED, "reserva_descartada")
            return self._invalid(text, "confirmar", "confirmar")

        value, error = self._parse(step, text)
        if step == "fecha" and error == "fecha" and not intents.looks_like_question(text):
            # "mejor la clásica" while asking for the date: change the visit, not an invalid date
            if other := V.match_visit(text, self.visits):
                data["visit"] = other.name
                return self._next_step(conv, P.GOT_VISIT.format(visit=other.name))
        if error:
            return self._invalid(text, step, error)

        if step == "nombre":
            data["name"] = value
            return self._next_step(conv, P.GOT_NAME.format(name=value))
        if step == "visita":
            data["visit"] = value.name
            return self._next_step(conv)
        if step == "fecha":
            data["date"] = value.isoformat()
            return self._next_step(conv)
        if step == "personas":
            if value > self.settings.max_group:
                msg = P.HANDOFF_BIG_GROUP.format(max_group=self.settings.max_group)
                return self._handoff(conv, "grupo_grande", text, msg)
            data["people"] = value
            return self._next_step(conv)
        # telefono
        data["phone"] = value
        return self._next_step(conv)

    def _parse(self, step: str, text: str):
        if step == "nombre":
            return booking.parse_name(text)
        if step == "visita":
            return V.parse_visit(text, self.visits)
        if step == "fecha":
            return booking.parse_date(text, self.today())
        if step == "personas":
            return booking.parse_people(text)
        return booking.parse_phone(text)

    def _invalid(self, text: str, step: str, error: str) -> Reply:
        """Invalid input: answer it if it was a side question, then ask again."""
        resume = P.RESUME.format(ask=self._ask(step))
        if intents.looks_like_question(text):
            # side questions are answered on their own (no follow-up memory) and do not
            # count towards the handoff limit
            ans = self.rag.answer(text)
            body = self._with_sources(ans) if ans.resolved else P.NOT_FOUND_IN_FLOW
            return Reply(body + resume, "consulta_en_reserva", sources=tuple(ans.sources))
        hint = P.INVALID[error]
        if step != "fecha" or error == "fecha":
            return Reply(hint + resume, "reserva_invalida")
        return Reply(f"{hint} {P.ASK['fecha']}", "reserva_invalida")
