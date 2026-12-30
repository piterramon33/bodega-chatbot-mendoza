"""Settings read from the environment (.env is loaded if present).

Everything lives in one frozen dataclass so tests can build their own
settings (offline embedder, temp folders) without touching os.environ.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # python-dotenv is optional
    pass

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _flag(name: str, default: bool = False) -> bool:
    return _env(name, str(default)).lower() in {"1", "true", "yes", "si", "sí"}


@dataclass(frozen=True)
class Settings:
    # LLM (any OpenAI-compatible endpoint)
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_max_tokens: int = 1024  # thinking models (Gemini, o-series) spend part of it on reasoning
    llm_reasoning_effort: str = ""  # "", "low", "medium"... sent only when set
    llm_fallback_models: tuple[str, ...] = ()  # tried in order when the main model is overloaded
    # Embeddings (separate endpoint so you can mix providers); "hash" = offline, tests only
    embed_base_url: str = "https://api.openai.com/v1"
    embed_api_key: str = ""
    embed_model: str = "text-embedding-3-small"
    # Offline mode: no API calls at all (hash embedder + sentence picker instead of an LLM)
    offline: bool = False

    # RAG
    docs_dir: Path = ROOT / "docs"
    index_dir: Path = ROOT / "data" / "chroma"
    collection: str = "bodega"
    chunk_size: int = 300
    chunk_overlap: int = 40
    top_k: int = 4
    min_score: float = 0.30

    # Conversation rules
    max_unresolved: int = 2  # unanswered replies in a row before handing off to a person
    max_group: int = 12  # larger groups are coordinated by a person (see politica_reservas.md)
    followup_minutes: int = 30  # how long the last question is kept for follow-ups; 0 = no memory

    # Storage and privacy
    db_path: Path = ROOT / "data" / "bodega.db"
    user_id_secret: str = "dev-only-change-me"
    data_key: str = ""  # encrypts names, phones and messages in SQLite; empty = plain text

    # Channels
    chat_api_key: str = ""  # POST /chat asks for it in X-API-Key; without one the endpoint is off
    telegram_bot_token: str = ""
    telegram_webhook_secret: str = ""
    admin_chat_id: str = ""  # optional Telegram chat that gets handoff alerts
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_api_version: str = "v21.0"

    @classmethod
    def from_env(cls) -> "Settings":
        llm_base = _env("LLM_BASE_URL", cls.llm_base_url)
        llm_key = _env("LLM_API_KEY")
        offline = _flag("OFFLINE")
        return cls(
            llm_base_url=llm_base,
            llm_api_key=llm_key,
            llm_model=_env("LLM_MODEL", cls.llm_model),
            llm_max_tokens=int(_env("LLM_MAX_TOKENS", str(cls.llm_max_tokens))),
            llm_reasoning_effort=_env("LLM_REASONING_EFFORT"),
            llm_fallback_models=tuple(m.strip() for m in _env("LLM_FALLBACK_MODELS").split(",") if m.strip()),
            embed_base_url=_env("EMBED_BASE_URL", llm_base),
            embed_api_key=_env("EMBED_API_KEY", llm_key),
            embed_model="hash" if offline else _env("EMBED_MODEL", cls.embed_model),
            offline=offline,
            docs_dir=Path(_env("DOCS_DIR", str(cls.docs_dir))),
            index_dir=Path(_env("INDEX_DIR", str(cls.index_dir))),
            collection=_env("COLLECTION", cls.collection),
            chunk_size=int(_env("CHUNK_SIZE", str(cls.chunk_size))),
            chunk_overlap=int(_env("CHUNK_OVERLAP", str(cls.chunk_overlap))),
            top_k=int(_env("TOP_K", str(cls.top_k))),
            # the offline hash embedder has its own scale: MIN_SCORE (tuned for real embeddings) is ignored
            min_score=0.15 if offline else float(_env("MIN_SCORE", str(cls.min_score))),
            max_unresolved=int(_env("MAX_UNRESOLVED", str(cls.max_unresolved))),
            max_group=int(_env("MAX_GROUP", str(cls.max_group))),
            followup_minutes=int(_env("FOLLOWUP_MINUTES", str(cls.followup_minutes))),
            db_path=Path(_env("DB_PATH", str(cls.db_path))),
            user_id_secret=_env("USER_ID_SECRET", cls.user_id_secret),
            data_key=_env("DATA_KEY"),
            chat_api_key=_env("CHAT_API_KEY"),
            telegram_bot_token=_env("TELEGRAM_BOT_TOKEN"),
            telegram_webhook_secret=_env("TELEGRAM_WEBHOOK_SECRET"),
            admin_chat_id=_env("ADMIN_CHAT_ID"),
            whatsapp_token=_env("WHATSAPP_TOKEN"),
            whatsapp_phone_number_id=_env("WHATSAPP_PHONE_NUMBER_ID"),
            whatsapp_verify_token=_env("WHATSAPP_VERIFY_TOKEN"),
            whatsapp_app_secret=_env("WHATSAPP_APP_SECRET"),
            whatsapp_api_version=_env("WHATSAPP_API_VERSION", cls.whatsapp_api_version),
        )

    def with_(self, **changes) -> "Settings":
        return replace(self, **changes)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings.from_env()
