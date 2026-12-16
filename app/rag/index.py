"""Step 4: the vector index (Chroma, persisted on disk, cosine similarity).

Adapted from rag-over-your-docs. The collection remembers which embedding
model built it and a fingerprint of the chunks it holds, so switching models
or editing /docs triggers a re-ingest instead of answering from stale vectors.
"""
from dataclasses import dataclass
from pathlib import Path

import chromadb
from chromadb.config import Settings as ChromaSettings

from .chunk import Chunk


@dataclass
class Hit:
    chunk: Chunk
    score: float  # cosine similarity, 1.0 = identical


class VectorIndex:
    def __init__(self, path: str | Path, collection: str):
        Path(path).mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(
            path=str(path), settings=ChromaSettings(anonymized_telemetry=False)
        )
        self._name = collection
        self._col = self._client.get_or_create_collection(collection, metadata={"hnsw:space": "cosine"})

    @property
    def embed_model(self) -> str | None:
        return (self._col.metadata or {}).get("embed_model")

    @property
    def fingerprint(self) -> str | None:
        return (self._col.metadata or {}).get("fingerprint")

    def reset(self, embed_model: str, fingerprint: str = "") -> None:
        try:
            self._client.delete_collection(self._name)
        except Exception:  # collection may not exist yet
            pass
        self._col = self._client.create_collection(
            self._name, metadata={"hnsw:space": "cosine", "embed_model": embed_model, "fingerprint": fingerprint}
        )

    def add(self, chunks: list[Chunk], vecs: list[list[float]], batch: int = 500) -> None:
        for i in range(0, len(chunks), batch):
            part = chunks[i : i + batch]
            self._col.add(
                ids=[c.id for c in part],
                embeddings=vecs[i : i + batch],
                documents=[c.text for c in part],
                metadatas=[{"source": c.source, "section": c.section, "n": c.n, "title": c.title} for c in part],
            )

    def count(self) -> int:
        return self._col.count()

    def search(self, query_vec: list[float], k: int = 4) -> list[Hit]:
        total = self.count()
        if total == 0:
            return []
        res = self._col.query(query_embeddings=[query_vec], n_results=min(k, total))
        hits = []
        for text, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0]):
            c = Chunk(text, meta["source"], meta["section"], meta["n"], meta.get("title", ""))
            hits.append(Hit(c, 1.0 - dist))
        return hits
