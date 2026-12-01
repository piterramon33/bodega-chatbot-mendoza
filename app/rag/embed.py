"""Step 3: turn text into vectors.

- ApiEmbedder: any OpenAI-compatible /v1/embeddings endpoint (default text-embedding-3-small).
- HashEmbedder (EMBED_MODEL=hash or OFFLINE=1): dependency-free bag of words with
  Spanish normalization. NOT semantic; it exists so tests and demos run without a key.
"""
from __future__ import annotations

import hashlib
import math
from typing import Protocol

from .text import tokens


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashEmbedder:
    name = "hash"

    def __init__(self, dim: int = 16384):
        self.dim = dim

    def _one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for w in tokens(text):
            h = int(hashlib.md5(w.encode()).hexdigest(), 16)
            # Each word goes to two signed buckets, so a hash collision between two
            # words shares at most half of their weight (and may cancel out).
            for part in (h & 0xFFFFFFFF, (h >> 32) & 0xFFFFFFFF):
                vec[part % self.dim] += 1.0 if (h >> (64 + part % 7)) & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._one(t) for t in texts]


class ApiEmbedder:
    def __init__(self, base_url: str, api_key: str, model: str, batch: int = 96, client=None):
        if client is None:
            if not api_key:
                raise RuntimeError(
                    "Falta EMBED_API_KEY / LLM_API_KEY en .env. Para probar sin claves usá OFFLINE=1."
                )
            from openai import OpenAI

            client = OpenAI(base_url=base_url, api_key=api_key)
        self.name = model
        self._model = model
        self._batch = batch
        self._client = client  # injectable for tests

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self._batch):
            # explicit "float": not every OpenAI-compatible provider supports the SDK's base64 default
            batch = texts[i : i + self._batch]
            resp = self._client.embeddings.create(model=self._model, input=batch, encoding_format="float")
            data = list(resp.data)
            # OpenAI returns an "index" per item; Gemini's compatible endpoint sends none,
            # in which case the response order is the input order.
            if all(d.index is not None for d in data):
                data.sort(key=lambda d: d.index)
            if len(data) != len(batch):
                raise RuntimeError(f"embeddings API returned {len(data)} vectors for {len(batch)} texts")
            out.extend(d.embedding for d in data)
        return out


def make_embedder(settings) -> Embedder:
    if settings.embed_model == "hash":
        return HashEmbedder()
    return ApiEmbedder(settings.embed_base_url, settings.embed_api_key, settings.embed_model)
