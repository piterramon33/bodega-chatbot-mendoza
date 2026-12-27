"""The RAG pipeline: load -> chunk -> embed -> index -> search -> answer (with citations)."""
from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field

from .answer import NO_SE, AnswerModel, make_llm
from .chunk import chunk
from .embed import Embedder, make_embedder
from .followup import Rewriter, clean_rewrite, looks_like_followup
from .index import Hit, VectorIndex
from .load import load
from .prices import missing_prices

# "[2]", and also "[1, 3]" / "[1][3]": models often cite several chunks at once.
CITATION = re.compile(r"\s*\[(\d+(?:\s*,\s*\d+)*)\]")
# "¡Hola! Sí, hay wifi…" in the middle of a chat: the bot already greeted (prompts.WELCOME).
# Only a short greeting up to its first punctuation mark is removed, never the answer itself.
GREETING = re.compile(r"^\s*¡?\s*(hola|buenas|buen d[ií]a)\b[^!.,?\n]{0,15}[!.,]\s*", re.IGNORECASE)
log = logging.getLogger("bodega")


def strip_greeting(text: str) -> str:
    rest = GREETING.sub("", text, count=1)
    if not rest or rest == text:
        return text
    return rest[0].upper() + rest[1:]


@dataclass
class RagAnswer:
    text: str  # user-facing text, citation markers removed
    resolved: bool  # False -> the docs did not answer the question
    sources: list[str] = field(default_factory=list)  # "file.md › Section" of each cited chunk
    files: list[str] = field(default_factory=list)  # cited file names, in order
    raw: str = ""  # model output with [n] markers
    hits: list[Hit] = field(default_factory=list)
    query: str = ""  # what was searched: the question, or its standalone rewrite


class Rag:
    def __init__(self, settings, embedder: Embedder | None = None, llm: AnswerModel | None = None,
                 rewriter: Rewriter | None = None):
        self.settings = settings
        self.embedder = embedder or make_embedder(settings)
        self.llm = llm or make_llm(settings)
        # Follow-ups are rewritten by the LLM when it can (ApiLLM.rewrite). The offline
        # sentence picker cannot, so offline every question is answered on its own.
        self.rewriter = rewriter or getattr(self.llm, "rewrite", None)
        self.index = VectorIndex(settings.index_dir, settings.collection)

    # --- indexing -------------------------------------------------------
    def _chunks(self):
        return chunk(load(self.settings.docs_dir), self.settings.chunk_size, self.settings.chunk_overlap)

    def fingerprint(self, chunks) -> str:
        """Hash of what would be indexed: model, chunk settings and every chunk's text."""
        h = hashlib.sha256()
        h.update(f"{self.embedder.name}|{self.settings.chunk_size}|{self.settings.chunk_overlap}".encode())
        for c in chunks:
            h.update(b"\x00" + c.embed_text.encode("utf-8"))
        return h.hexdigest()

    def ingest(self, chunks=None) -> int:
        chunks = self._chunks() if chunks is None else chunks
        vecs = self.embedder.embed([c.embed_text for c in chunks])
        self.index.reset(self.embedder.name, self.fingerprint(chunks))
        self.index.add(chunks, vecs)
        return len(chunks)

    def ensure_index(self) -> int:
        """Ingest on first run, or when the docs, the chunk settings or the embedding
        model changed since the last ingest (reading and chunking /docs is cheap; only
        embedding costs API calls, and that only happens when something changed)."""
        chunks = self._chunks()
        if (self.index.count() == 0 or self.index.embed_model != self.embedder.name
                or self.index.fingerprint != self.fingerprint(chunks)):
            return self.ingest(chunks)
        return self.index.count()

    # --- querying -------------------------------------------------------
    def search(self, question: str) -> list[Hit]:
        """Top-k chunks, or [] when even the best one is below MIN_SCORE.

        MIN_SCORE is a gate on the *best* match (is the question about our docs at all?),
        not a filter on every chunk: "¿un blanco para pescado?" matches a FAQ entry best
        (0.55) and the Chardonnay a bit lower (0.52); the LLM must see both to answer.
        """
        qvec = self.embedder.embed([question])[0]
        hits = self.index.search(qvec, k=self.settings.top_k)
        if not hits or hits[0].score < self.settings.min_score:
            return []
        return hits

    def standalone(self, question: str, previous: str | None) -> str:
        """The question to search for: a follow-up of `previous` is rewritten to stand alone.

        Never raises: if the rewrite fails or looks wrong, the original question is used.
        """
        if not previous or self.rewriter is None or not looks_like_followup(question):
            return question
        try:
            return clean_rewrite(self.rewriter(question, previous), question)
        except Exception:  # API down: answer the question as it came rather than fail
            log.warning("follow-up rewrite failed, using the question as is", exc_info=True)
            return question

    def answer(self, question: str, previous: str | None = None) -> RagAnswer:
        query = self.standalone(question, previous)
        hits = self.search(query)
        if not hits:  # nothing relevant enough: refuse without spending tokens
            return RagAnswer("", resolved=False, query=query)
        raw = self.llm(query, hits)
        cited = [int(n) for group in CITATION.findall(raw) for n in group.split(",")]
        valid = [n for n in dict.fromkeys(cited) if 1 <= n <= len(hits)]
        # An answer with no valid citation is treated as unsupported, not shown to the user.
        if raw.strip().upper().startswith(NO_SE) or not valid:
            return RagAnswer("", resolved=False, raw=raw, hits=hits, query=query)
        sources = list(dict.fromkeys(hits[n - 1].chunk.label for n in valid))
        files = list(dict.fromkeys(hits[n - 1].chunk.source for n in valid))
        text = CITATION.sub("", raw).strip()
        text = re.sub(r"\s*,(?=\s*[,.;:!?])", "", text)  # "28.000 [2], y" left "28.000,, y"
        text = strip_greeting(text)
        missing, price_list = missing_prices(query, text, hits)
        if missing:
            log.info("the model left out %d price(s), added from the docs", len(missing))
            text += f"\n\nTambién: {'; '.join(missing)}."
            if price_list.chunk.label not in sources:
                sources.append(price_list.chunk.label)
            if price_list.chunk.source not in files:
                files.append(price_list.chunk.source)
        return RagAnswer(text, True, sources, files, raw, hits, query)
