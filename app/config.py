"""Server configuration, loaded explicitly from the repository's .env."""

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_api_keys(file_path: str, inline: str) -> tuple[str, ...]:
    """Merge a keys file (one per line, # comments) with a comma-separated list."""
    path = PROJECT_ROOT / file_path
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.is_file() else []
    keys = (key.strip() for key in [*lines, *inline.split(",")])
    return tuple(dict.fromkeys(key for key in keys if key and not key.startswith("#")))


@dataclass(frozen=True, repr=False)
class Settings:
    storage_backend: str
    database_model: str
    database_url: str
    gemini_api_key: str
    gemini_base_url: str
    gemini_model: str
    recommendation_llm_enabled: bool
    hus_rag_llm_enabled: bool = True
    hus_rag_llm_model: str = "gemini-3.5-flash-lite"
    hus_embedding_model: str = "models/gemini-embedding-001"
    hus_embedding_dimensions: int = 1024
    hus_pgvector_collection: str = "hus_rag_chunks_1024"
    auto_sync_document_reviews: bool = False
    hus_warmup_on_startup: bool = True
    hus_pipeline: str = "v1"
    gemini_api_keys: tuple[str, ...] = ()
    api_key_cooldown_seconds: float = 60.0


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    backend = os.getenv("STORAGE_BACKEND", "postgres").strip().lower()
    if backend not in {"postgres", "json"}:
        raise ValueError("STORAGE_BACKEND must be postgres or json")
    database_model = os.getenv("DATABASE_MODEL", "hus").strip().lower()
    if database_model not in {"hus", "legacy"}:
        raise ValueError("DATABASE_MODEL must be hus or legacy")
    database_url = os.getenv("DATABASE_URL", "").strip()
    if backend == "postgres":
        try:
            url = make_url(database_url)
            valid = url.get_backend_name() == "postgresql" and bool(url.database)
        except (ArgumentError, ValueError):
            valid = False
        if not valid:
            raise ValueError("DATABASE_URL must identify a PostgreSQL database")
    raw_embed_dim = os.getenv("HUS_EMBEDDING_DIMENSIONS", "1024").strip()
    try:
        embed_dim = int(raw_embed_dim)
    except ValueError as exc:
        raise ValueError("HUS_EMBEDDING_DIMENSIONS must be 1024") from exc
    if embed_dim != 1024:
        raise ValueError("HUS_EMBEDDING_DIMENSIONS must be 1024")
    hus_warmup_raw = os.getenv("HUS_WARMUP_ON_STARTUP", "true").strip().casefold()
    if hus_warmup_raw not in {"1", "true", "yes", "on", "0", "false", "no", "off"}:
        raise ValueError("HUS_WARMUP_ON_STARTUP must be a boolean value")
    hus_pipeline = os.getenv("HUS_PIPELINE", "v1").strip().casefold() or "v1"
    if hus_pipeline not in {"v1", "v2", "v3"}:
        raise ValueError("HUS_PIPELINE must be v1, v2 or v3")
    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_api_keys = _load_api_keys(
        os.getenv("GEMINI_API_KEYS_FILE", "").strip(), os.getenv("GEMINI_API_KEYS", "")
    )
    try:
        api_key_cooldown_seconds = float(os.getenv("API_KEY_COOLDOWN_SECONDS", "").strip() or 60)
    except ValueError as exc:
        raise ValueError("API_KEY_COOLDOWN_SECONDS must be a number") from exc
    return Settings(
        storage_backend=backend,
        database_model=database_model,
        database_url=database_url,
        gemini_api_key=gemini_api_key or (gemini_api_keys[0] if gemini_api_keys else ""),
        gemini_api_keys=gemini_api_keys,
        gemini_base_url=os.getenv("GEMINI_BASE_URL", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash",
        recommendation_llm_enabled=os.getenv("RECOMMENDATION_LLM_ENABLED", "true")
        .strip()
        .casefold()
        not in {"0", "false", "no", "off"},
        hus_rag_llm_enabled=os.getenv("HUS_RAG_LLM_ENABLED", "true").strip().lower()
        in {"1", "true", "yes", "on"},
        hus_rag_llm_model=os.getenv("HUS_RAG_LLM_MODEL", "gemini-3.5-flash-lite").strip()
        or "gemini-3.5-flash-lite",
        hus_embedding_model=os.getenv("HUS_EMBEDDING_MODEL", "models/gemini-embedding-001").strip()
        or "models/gemini-embedding-001",
        hus_embedding_dimensions=embed_dim,
        hus_pgvector_collection=os.getenv("HUS_PGVECTOR_COLLECTION", "hus_rag_chunks_1024").strip()
        or "hus_rag_chunks_1024",
        auto_sync_document_reviews=os.getenv("AUTO_SYNC_DOCUMENT_REVIEWS", "false")
        .strip()
        .casefold()
        in {"1", "true", "yes", "on"},
        hus_warmup_on_startup=hus_warmup_raw in {"1", "true", "yes", "on"},
        api_key_cooldown_seconds=api_key_cooldown_seconds,
        hus_pipeline=hus_pipeline,
    )


load_settings = get_settings
