"""
retrieval/hybrid.py
-------------------
Step 2: Hybrid search combining dense semantic search and BM25 keyword search.

Flow:
  1. Dense search retrieves top ~20 candidates using BAAI/bge-base-en-v1.5 embeddings.
  2. BM25 search retrieves top ~20 candidates using tokenized keyword matching.
  3. Reciprocal Rank Fusion (RRF with k=60) merges both ranked lists.
  4. Keeps the dense cosine score on each result for the UI and downstream components.
  5. Caches the BM25 index per document_id; cache is invalidated on re-ingest or delete.
"""

import os
import re
from typing import Any

from rank_bm25 import BM25Okapi

from retrieval.embedder import embed_query
from retrieval.vector_store import (
    get_document_chunks,
    search as dense_search,
)

# BM25 index and chunk cache: {document_id: (BM25Okapi, list_of_chunks)}
_bm25_cache: dict[str, tuple[BM25Okapi, list[dict[str, Any]]]] = {}

# Switchable via environment variable (default: true)
ENABLE_BM25 = os.getenv("ENABLE_BM25", "true").lower() in ("true", "1", "yes")

RRF_K = 60
DENSE_TOP_K = 20
BM25_TOP_K = 20


def tokenize(text: str) -> list[str]:
    """
    Tokenize text preserving numbers, decimals, percentages, acronyms, and hyphenated terms.
    e.g. '93.42', '0.198', '40%', 'UDISE', 'UDISE+', 'scikit-learn', 'v1.2'.
    """
    pattern = re.compile(r"\d+(?:\.\d+)?%?|[a-zA-Z0-9]+(?:[-_+][a-zA-Z0-9]+)*|\w+")
    raw_tokens = pattern.findall(text)
    tokens: list[str] = []
    for t in raw_tokens:
        tl = t.lower()
        tokens.append(tl)
        # Also include the bare number if token ends with % (e.g. '40%' -> '40%'+'40')
        if tl.endswith("%") and len(tl) > 1:
            tokens.append(tl[:-1])
    return tokens


def get_or_create_bm25_index(document_id: str) -> tuple[BM25Okapi, list[dict[str, Any]]]:
    """
    Get cached BM25 index for document_id or build it from Qdrant stored chunks.
    """
    global _bm25_cache
    if document_id in _bm25_cache:
        return _bm25_cache[document_id]

    chunks = get_document_chunks(document_id)
    if not chunks:
        # Empty document or not found
        dummy_bm25 = BM25Okapi([["empty"]])
        _bm25_cache[document_id] = (dummy_bm25, [])
        return dummy_bm25, []

    corpus = [tokenize(c.get("index_text", c.get("text", ""))) for c in chunks]
    bm25 = BM25Okapi(corpus)
    _bm25_cache[document_id] = (bm25, chunks)
    return bm25, chunks


def invalidate_bm25_cache(document_id: str | None = None) -> None:
    """
    Invalidate BM25 cache for a specific document, or all documents if document_id is None.
    """
    global _bm25_cache
    if document_id is None:
        _bm25_cache.clear()
    else:
        _bm25_cache.pop(document_id, None)


def hybrid_search(
    query_text: str,
    document_id: str | None = None,
    top_k: int = 5,
    dense_candidates: int = DENSE_TOP_K,
    bm25_candidates: int = BM25_TOP_K,
    rrf_k: int = RRF_K,
    query_vector: list[float] | None = None,
) -> list[dict[str, Any]]:
    """
    Perform hybrid retrieval:
      1. Dense search (BGE embeddings + Qdrant) -> top dense_candidates
      2. BM25 search (tokenized keyword matching) -> top bm25_candidates
      3. Reciprocal Rank Fusion (RRF) -> merged top_k candidates

    Preserves the dense cosine score for each chunk (for UI compatibility).
    """
    # If BM25 is disabled via ENABLE_BM25=false, return pure dense search results
    if not ENABLE_BM25 or not document_id:
        if query_vector is None:
            query_vector = embed_query(query_text)
        return dense_search(query_vector, document_id=document_id, top_k=top_k)

    # 1. Dense retrieval
    if query_vector is None:
        query_vector = embed_query(query_text)
    dense_results = dense_search(query_vector, document_id=document_id, top_k=dense_candidates)

    if not document_id:
        return dense_results[:top_k]

    # Map dense scores by chunk_id
    dense_scores: dict[str, float] = {c["chunk_id"]: c["score"] for c in dense_results}
    chunks_by_id: dict[str, dict[str, Any]] = {c["chunk_id"]: dict(c) for c in dense_results}

    # 2. BM25 retrieval
    bm25_index, doc_chunks = get_or_create_bm25_index(document_id)
    query_tokens = tokenize(query_text)

    bm25_results: list[dict[str, Any]] = []
    if doc_chunks and query_tokens:
        scores = bm25_index.get_scores(query_tokens)
        scored_indices = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        # Select top candidates with score > 0
        top_indices = [i for i in scored_indices[:bm25_candidates] if scores[i] > 0]
        for idx in top_indices:
            chunk = doc_chunks[idx]
            cid = chunk["chunk_id"]
            if cid not in chunks_by_id:
                chunks_by_id[cid] = dict(chunk)
            bm25_results.append(chunks_by_id[cid])

    # 3. Reciprocal Rank Fusion
    rrf_scores: dict[str, float] = {}

    # Dense ranks
    for rank, chunk in enumerate(dense_results, start=1):
        cid = chunk["chunk_id"]
        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + (1.0 / (rrf_k + rank))

    # BM25 ranks
    for rank, chunk in enumerate(bm25_results, start=1):
        cid = chunk["chunk_id"]
        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + (1.0 / (rrf_k + rank))

    # Sort merged candidates by RRF score descending
    sorted_ids = sorted(rrf_scores.keys(), key=lambda cid: rrf_scores[cid], reverse=True)

    final_chunks: list[dict[str, Any]] = []
    for cid in sorted_ids[:top_k]:
        chunk = chunks_by_id[cid]
        # Keep original dense score if available; otherwise use 0.0 or best available
        score = dense_scores.get(cid, 0.0)
        chunk_copy = dict(chunk)
        chunk_copy["score"] = score
        chunk_copy["rrf_score"] = round(rrf_scores[cid], 5)
        final_chunks.append(chunk_copy)

    return final_chunks
