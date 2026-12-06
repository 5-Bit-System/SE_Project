"""CLI to idempotently index canonical HUS F1/F3 chunks into pgvector (1024d cosine).

Usage:
    python -m tools.index_hus_pgvector
    python -m tools.index_hus_pgvector --force --batch-size 64
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from app.config import get_settings
from app.hus.graph.llm import build_embeddings
from app.hus.graph.vector_store import (
    build_pgvector_store,
    resolve_hus_postgres_url,
    sync_release_to_pgvector,
)
from app.hus.rag_loader import HUSRAGData


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Index HUS F1/F3 chunks into pgvector (1024d).")
    parser.add_argument("--force", action="store_true", help="Re-embed even if release_sha256 already matches.")
    parser.add_argument("--batch-size", type=int, default=40, help="Embedding batch size (default: 40).")
    parser.add_argument(
        "--max-per-minute",
        type=int,
        default=80,
        help="Rate-limit ceiling in chunks/minute (0 disables proactive pacing; default: 80 for Free Tier safety).",
    )
    parser.add_argument("--hnsw-m", type=int, default=16, help="HNSW graph m parameter (default: 16).")
    parser.add_argument(
        "--hnsw-ef-construction",
        type=int,
        default=64,
        help="HNSW ef_construction parameter (default: 64).",
    )
    parser.add_argument("--rag-root", type=Path, default=None, help="Optional override for HUS RAG release root.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    settings = get_settings()
    data = HUSRAGData.load_current(args.rag_root) if args.rag_root else HUSRAGData.load_current()
    embeddings = build_embeddings(settings)
    conn_url = resolve_hus_postgres_url(settings)
    store = build_pgvector_store(
        conn_url,
        embeddings,
        collection_name=settings.hus_pgvector_collection,
        embedding_length=settings.hus_embedding_dimensions,
    )
    result = sync_release_to_pgvector(
        data,
        store,
        embedding_model=settings.hus_embedding_model,
        batch_size=args.batch_size,
        force=args.force,
        max_items_per_minute=args.max_per_minute,
        hnsw_m=args.hnsw_m,
        hnsw_ef_construction=args.hnsw_ef_construction,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
