"""The RAG pipeline: load -> chunk -> embed -> index -> search -> answer (with citations)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .answer import NO_SE, AnswerModel, make_llm
from .chunk import chunk
from .embed import Embedder, make_embedder
from .index import Hit, VectorIndex
from .load import load

CITATION = re.compile(r"\s*\[(\d+)\]")


@dataclass
class RagAnswer:
    text: str  # user-facing text, citation markers removed
    resolved: bool  # False -> the docs did not answer the question
    sources: list[str] = field(default_factory=list)  # "file.md › Section" of each cited chunk
    files: list[str] = field(default_factory=list)  # cited file names, in order
    raw: str = ""  # model output with [n] markers
    hits: list[Hit] = field(default_factory=list)


class Rag:
    def __init__(self, settings, embedder: Embedder | None = None, llm: AnswerModel | None = None):
        self.settings = settings
        self.embedder = embedder or make_embedder(settings)
        self.llm = llm or make_llm(settings)
        self.index = VectorIndex(settings.index_dir, settings.collection)

    # --- indexing -------------------------------------------------------
    def ingest(self) -> int:
        chunks = chunk(load(self.settings.docs_dir), self.settings.chunk_size, self.settings.chunk_overlap)
        vecs = self.embedder.embed([c.embed_text for c in chunks])
        self.index.reset(self.embedder.name)
        self.index.add(chunks, vecs)
        return len(chunks)

    def ensure_index(self) -> int:
        """Ingest on first run, or when the embedding model changed since the last ingest."""
        if self.index.count() == 0 or self.index.embed_model != self.embedder.name:
            return self.ingest()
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

    def answer(self, question: str) -> RagAnswer:
        hits = self.search(question)
        if not hits:  # nothing relevant enough: refuse without spending tokens
            return RagAnswer("", resolved=False)
        raw = self.llm(question, hits)
        cited = [int(n) for n in CITATION.findall(raw)]
        valid = [n for n in dict.fromkeys(cited) if 1 <= n <= len(hits)]
        # An answer with no valid citation is treated as unsupported, not shown to the user.
        if raw.strip().upper().startswith(NO_SE) or not valid:
            return RagAnswer("", resolved=False, raw=raw, hits=hits)
        sources = list(dict.fromkeys(hits[n - 1].chunk.label for n in valid))
        files = list(dict.fromkeys(hits[n - 1].chunk.source for n in valid))
        text = CITATION.sub("", raw).strip()
        return RagAnswer(text, True, sources, files, raw, hits)
