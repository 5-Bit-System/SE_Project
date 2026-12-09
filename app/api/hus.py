"""HUS RAG API router.

Exposes authenticated LangGraph Q&A, hybrid retrieval, catalog discovery,
and source document streaming for HUS curriculum data in the main application.
"""

from __future__ import annotations

from app.hus.router import (
    LABELS,
    current_runtime,
    get_hus_runtime,
    router,
)

__all__ = ["LABELS", "current_runtime", "get_hus_runtime", "router"]
