"""Shared fixtures. Everything runs offline: hash embedder, sentence-picker LLM, temp folders."""
from datetime import date
from pathlib import Path

import pytest

from app.config import ROOT, Settings
from app.rag.retriever import Rag

TODAY = date(2026, 12, 1)  # fixed "today" so date validation is deterministic


def offline_settings(tmp: Path, **over) -> Settings:
    base = Settings(
        offline=True,
        embed_model="hash",
        min_score=0.15,
        docs_dir=ROOT / "docs",
        index_dir=tmp / "chroma",
        db_path=tmp / "bodega.db",
        user_id_secret="test-secret",
    )
    return base.with_(**over)


@pytest.fixture(scope="session")
def shared_tmp(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("bodega")


@pytest.fixture(scope="session")
def rag(shared_tmp) -> Rag:
    r = Rag(offline_settings(shared_tmp))
    r.ingest()
    return r


@pytest.fixture
def settings(tmp_path, shared_tmp) -> Settings:
    # fresh database per test, shared (already built) vector index
    return offline_settings(shared_tmp).with_(db_path=tmp_path / "bodega.db")
