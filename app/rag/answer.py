"""Step 6: answer from the retrieved chunks only, citing them as [n]."""
from __future__ import annotations

import logging
import re
from typing import Protocol

from .index import Hit
from .text import tokens

log = logging.getLogger("bodega")

NO_SE = "NO_SE"  # sentinel the model must return when the passages lack the answer

SYSTEM_PROMPT = f"""Sos el asistente virtual de Bodega Ejemplo Los Andes, una bodega (ficticia) de Mendoza.
Respondés preguntas de visitantes usando SOLO los fragmentos numerados del contexto.

Reglas:
- Usá únicamente datos que estén en los fragmentos. Nada de conocimiento externo.
- Después de cada dato, citá el fragmento entre corchetes, por ejemplo: "La visita clásica dura 60 minutos [2]."
- Nunca inventes ni estimes precios, stock, disponibilidad, fechas ni horarios. Si un dato no figura, no lo des.
- No confirmes reservas ni lugares disponibles: las reservas que se piden por chat quedan pendientes hasta que el equipo las confirma.
- Si los fragmentos no alcanzan para responder, respondé exactamente: {NO_SE}
- Hablá en español rioplatense, con tono cercano y tratando de "vos". Máximo 3 oraciones, sin listas largas.
- No saludes ni te presentes: la conversación ya empezó. Respondé directo a la pregunta.
- Si te piden precios o tarifas en general, nombrá todas las que estén en el contexto, sin omitir ninguna."""


class AnswerModel(Protocol):
    def __call__(self, question: str, hits: list[Hit]) -> str: ...


def build_context(hits: list[Hit]) -> str:
    return "\n\n".join(f"[{i}] ({h.chunk.label})\n{h.chunk.text}" for i, h in enumerate(hits, 1))


class ApiLLM:
    """Any OpenAI-compatible chat completions endpoint."""

    RETRYABLE = {429, 500, 502, 503, 504}  # overloaded / quota / transient: try the next model

    def __init__(self, base_url: str, api_key: str, model: str, client=None,
                 max_tokens: int = 1024, reasoning_effort: str = "", fallbacks: tuple[str, ...] = ()):
        if client is None:
            if not api_key:
                raise RuntimeError("Falta LLM_API_KEY en .env. Para probar sin claves usá OFFLINE=1.")
            from openai import OpenAI

            # a chat user is waiting: fail fast and move on to the fallback model
            client = OpenAI(base_url=base_url, api_key=api_key, timeout=30, max_retries=1)
        self._client = client  # injectable for tests
        self._models = [model, *[m for m in fallbacks if m and m != model]]
        self._max_tokens = max_tokens
        self._reasoning_effort = reasoning_effort

    def __call__(self, question: str, hits: list[Hit]) -> str:
        return self._complete([
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Contexto:\n{build_context(hits)}\n\nPregunta: {question}"},
        ])

    def rewrite(self, question: str, previous: str) -> str:
        """Follow-up -> standalone question (see followup.py). Same models and fallbacks."""
        from .followup import rewrite_messages

        return self._complete(rewrite_messages(question, previous))

    def _complete(self, messages: list[dict]) -> str:
        import openai

        extra = {"reasoning_effort": self._reasoning_effort} if self._reasoning_effort else {}
        last_error: Exception | None = None
        for model in self._models:
            try:
                resp = self._client.chat.completions.create(
                    model=model, temperature=0, max_tokens=self._max_tokens, messages=messages, **extra
                )
            except openai.APIStatusError as e:
                if e.status_code not in self.RETRYABLE:
                    raise
                last_error = e
            except (openai.APITimeoutError, openai.APIConnectionError) as e:
                last_error = e
            else:
                # an empty answer (the model spent the budget thinking) has no citation -> unresolved
                return (resp.choices[0].message.content or "").strip()
            log.warning("LLM %s failed (%s), trying the next model", model, type(last_error).__name__)
        raise last_error  # every model failed: the engine answers with a "technical problem" message


# Question words that say *what kind* of answer is wanted, not *what about*.
GENERIC = {"cuanto", "cuanta", "cuantos", "cuantas", "precio", "horario", "info", "informacion", "consulta"}


class OfflineLLM:
    """No-LLM stand-in: returns the line of the context that best overlaps the question.

    It copies text instead of reasoning, so it is only good enough for tests and
    key-less demos. To avoid quoting the wrong fact (asked for a Syrah, answers
    with the Chardonnay's price), a question with a meaningful word that appears
    nowhere in the documents gets NO_SE: the docs cannot be talking about it.
    """

    def __init__(self, docs_dir=None):
        self._docs_dir = docs_dir
        self._vocab: set[str] | None = None

    def _vocabulary(self) -> set[str] | None:
        if self._vocab is None and self._docs_dir is not None:
            from .chunk import chunk
            from .load import load

            self._vocab = set()
            for c in chunk(load(self._docs_dir)):
                self._vocab |= set(tokens(c.embed_text))
        return self._vocab

    def __call__(self, question: str, hits: list[Hit]) -> str:
        q = set(tokens(question))
        vocab = self._vocabulary()
        if vocab is not None and any(len(w) >= 4 and w not in GENERIC and w not in vocab for w in q):
            return NO_SE
        best, best_score, best_n = "", 0, 1
        for n, h in enumerate(hits, 1):
            for line in re.split(r"\n+|(?<=[.!?])\s+", h.chunk.text):
                line = line.strip().lstrip("->").strip(" -")
                if not line:
                    continue
                score = len(q & set(tokens(line)))
                if score > best_score:
                    best, best_score, best_n = line, score, n
        return f"{best} [{best_n}]" if best else NO_SE


def make_llm(settings) -> AnswerModel:
    if settings.offline:
        return OfflineLLM(settings.docs_dir)
    return ApiLLM(settings.llm_base_url, settings.llm_api_key, settings.llm_model,
                  max_tokens=settings.llm_max_tokens, reasoning_effort=settings.llm_reasoning_effort,
                  fallbacks=settings.llm_fallback_models)
