"""
retrieval/reranker.py
---------------------
Step 3: Local cross-encoder reranker using BAAI/bge-reranker-base.

Takes candidates retrieved by hybrid search (dense + BM25), scores each
(question, chunk) pair with a cross-encoder that evaluates full cross-attention,
and returns the top candidates sorted by relevance.
"""

import os
import time
from typing import Any

from sentence_transformers import CrossEncoder

RERANKER_MODEL = "BAAI/bge-reranker-base"
_reranker: CrossEncoder | None = None

# Switchable via environment variable (default: false as requested)
ENABLE_RERANKER = os.getenv("ENABLE_RERANKER", "false").lower() in ("true", "1", "yes")
RERANK_CANDIDATES = int(os.getenv("RERANK_CANDIDATES", "12"))


def get_reranker() -> CrossEncoder:
    """Load the cross-encoder model once and reuse it."""
    global _reranker
    if _reranker is None:
        _reranker = CrossEncoder(RERANKER_MODEL)
    return _reranker


def rerank(
    query: str,
    chunks: list[dict[str, Any]],
    top_k: int = 6,
    candidate_limit: int | None = None,
) -> list[dict[str, Any]]:
    """
    Rerank chunks using the BAAI/bge-reranker-base CrossEncoder.
    If ENABLE_RERANKER is False (default), returns chunks[:top_k] immediately.

    Parameters:
        query: User question string.
        chunks: List of chunk dictionaries (must contain 'text').
        top_k: Number of highest-scoring chunks to return.
        candidate_limit: Maximum number of input candidates to feed to the reranker (defaults to RERANK_CANDIDATES).

    Returns:
        List of chunks sorted descending by relevance, containing 'score'
        (dense score for UI display) and 'rerank_score' (if reranked).
    """
    if not chunks:
        return []

    # If reranker is disabled, return candidate chunks directly
    if not ENABLE_RERANKER:
        return chunks[:top_k]

    limit = candidate_limit or RERANK_CANDIDATES
    to_rerank = chunks[:limit]

    model = get_reranker()
    pairs = [(query, c.get("text", "")) for c in to_rerank]

    t0 = time.perf_counter()
    scores = model.predict(pairs)
    elapsed_ms = (time.perf_counter() - t0) * 1000

    scored_chunks: list[dict[str, Any]] = []
    for chunk, score in zip(to_rerank, scores):
        c_copy = dict(chunk)
        c_copy["rerank_score"] = float(score)
        scored_chunks.append(c_copy)

    # Sort descending by cross-encoder score
    scored_chunks.sort(key=lambda c: c["rerank_score"], reverse=True)
    return scored_chunks[:top_k]
