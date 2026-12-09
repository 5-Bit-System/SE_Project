"""Tests for HUS RAG LangGraph/pgvector configuration settings."""

from __future__ import annotations

import pytest

from app.config import get_settings


def test_hus_rag_vector_settings_defaults_and_dim_validation(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "json")
    monkeypatch.delenv("HUS_EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("HUS_EMBEDDING_DIMENSIONS", raising=False)
    monkeypatch.delenv("HUS_PGVECTOR_COLLECTION", raising=False)
    get_settings.cache_clear()
    try:
        settings = get_settings()
        assert settings.hus_embedding_model == "models/gemini-embedding-001"
        assert settings.hus_embedding_dimensions == 1024
        assert settings.hus_pgvector_collection == "hus_rag_chunks_1024"

        monkeypatch.setenv("HUS_EMBEDDING_DIMENSIONS", "768")
        get_settings.cache_clear()
        with pytest.raises(ValueError, match="1024"):
            get_settings()
    finally:
        get_settings.cache_clear()
