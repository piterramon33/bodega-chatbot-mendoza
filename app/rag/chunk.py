"""Step 2: split documents into chunks.

Markdown files are split by `##` heading first, so a wine and its price (or a
visit and its tariff) always land in the same chunk and every citation points
to one section. Long sections, PDFs and plain text fall back to the
overlapping word windows of rag-over-your-docs (1 token ~ 0.75 words).
"""
import re
from dataclasses import dataclass

from .load import Page

WORDS_PER_TOKEN = 0.75


@dataclass
class Chunk:
    text: str  # what the LLM reads and the user is quoted
    source: str  # file name
    section: str  # heading (markdown) or "p. N" (pdf)
    n: int  # position of the chunk inside its section
    title: str = ""  # document title, used to give the embedding some context

    @property
    def id(self) -> str:
        return f"{self.source}#{_slug(self.section)}:{self.n}"

    @property
    def label(self) -> str:
        return f"{self.source} › {self.section}" if self.section else self.source

    @property
    def embed_text(self) -> str:
        # The section heading ("Malbec Reserva 2021") is the best summary of a chunk.
        # The document title is left out: it repeats in every chunk of the file and
        # would pull short chunks (like the disclaimer) to the top.
        return f"{self.section}\n{self.text}" if self.section else self.text


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "doc"


def split_text(text: str, size: int = 300, overlap: int = 40) -> list[str]:
    if overlap >= size:
        raise ValueError("overlap must be smaller than size")
    win = max(1, int(size * WORDS_PER_TOKEN))
    step = max(1, win - int(overlap * WORDS_PER_TOKEN))
    spans = [m.span() for m in re.finditer(r"\S+", text)]
    if not spans:
        return []
    out = []
    for start in range(0, len(spans), step):
        window = spans[start : start + win]
        out.append(text[window[0][0] : window[-1][1]])
        if start + win >= len(spans):
            break
    return out


def split_markdown(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Return (document title, [(section heading, section body), ...]).

    Lines starting with ">" are notes for humans (e.g. "fictional winery" disclaimers)
    and are not indexed: they would otherwise match every question about the file.
    """
    title = ""
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in text.splitlines():
        if line.lstrip().startswith(">"):
            continue
        if line.startswith("# ") and not title:
            title = line[2:].strip()
            continue
        if line.startswith("## "):
            sections.append((line[3:].strip(), []))
            continue
        sections[-1][1].append(line)
    out = []
    for heading, lines in sections:
        body = "\n".join(lines).strip()
        if body:
            out.append((heading or title, body))
    return title, out


def chunk(pages: list[Page], size: int = 300, overlap: int = 40) -> list[Chunk]:
    chunks: list[Chunk] = []
    for p in pages:
        if p.source.lower().endswith(".md"):
            title, sections = split_markdown(p.text)
        else:
            title, sections = "", [(f"p. {p.page}" if p.page else "", p.text)]
        for heading, body in sections:
            for n, piece in enumerate(split_text(body, size, overlap)):
                chunks.append(Chunk(piece, p.source, heading, n, title))
    return chunks
