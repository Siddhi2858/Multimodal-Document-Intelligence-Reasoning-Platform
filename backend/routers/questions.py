"""
routers/questions.py
---------------------
Question-answering endpoint.

Routes:
  POST /api/documents/{id}/ask  → ask a question about a document
"""

from datetime import datetime
import logging
import time

from fastapi import APIRouter, HTTPException

from models.qa import AskRequest, QuestionResponse, QuestionSource
from models.history import HistoryEntry
from data.catalogue import find_document
from data.history import add_to_history
from rag.answerer import answer_question
from retrieval.embedder import embed_query
from retrieval.hybrid import hybrid_search
from retrieval.reranker import rerank
from retrieval.vector_store import count_chunks, search

logger = logging.getLogger(__name__)

TOP_K = 8
SNIPPET_CHARS = 250


def _snippet(text: str) -> str:
    """Shorten a chunk to a readable snippet for the citation card."""
    text = " ".join(text.split())
    return text if len(text) <= SNIPPET_CHARS else text[:SNIPPET_CHARS].rstrip() + "..."


router = APIRouter(tags=["Questions"])


@router.post("/documents/{document_id}/ask", response_model=QuestionResponse)
def ask_question(document_id: str, body: AskRequest):
    """
    Answer a natural-language question about a document.

    How it works:
      1. The document must exist in the catalogue (404 if not).
      2. The document must be processed ("ready") and indexed, else 409.
      3. The question is embedded and the top chunks are retrieved.
      4. The LLM answers from those chunks only, with page citations.
      5. If the document does not contain the answer, found=False is
         returned so the frontend shows its "answer not found" state.
      6. Every question is added to the history store.

    Request body:
      { "question": "Your question here?" }
    """
    t_start = time.perf_counter()

    # Validate document exists
    document = find_document(document_id)
    if document is None:
        raise HTTPException(
            status_code=404,
            detail=f"Document '{document_id}' not found.",
        )

    question_text = body.question.strip()

    if not question_text:
        raise HTTPException(
            status_code=400,
            detail="Question must not be empty.",
        )

    # The document must be fully processed and indexed
    if document.processing_status != "ready" or count_chunks(document_id) == 0:
        raise HTTPException(
            status_code=409,
            detail="This document is not indexed yet. Upload a PDF and wait until processing finishes.",
        )

    # 1. Question embedding
    t0_embed = time.perf_counter()
    try:
        query_vec = embed_query(question_text)
    except Exception as exc:
        logger.error("Failed to embed question: %s", exc)
        raise HTTPException(status_code=500, detail=f"Failed to generate question embedding: {exc}")
    t_embed_ms = (time.perf_counter() - t0_embed) * 1000

    # 2. Hybrid retrieval (Dense BGE + BM25 RRF) + Cross-Encoder Reranking
    t0_retrieval = time.perf_counter()
    try:
        fused = hybrid_search(question_text, document_id=document_id, top_k=20, query_vector=query_vec)
        chunks = rerank(question_text, fused, top_k=TOP_K)
    except Exception as exc:
        logger.error("Hybrid retrieval/reranking failed for doc '%s': %s", document_id, exc)
        raise HTTPException(status_code=500, detail=f"Document search failed: {exc}")
    t_retrieval_ms = (time.perf_counter() - t0_retrieval) * 1000

    # 3. LLM answer generation
    t0_generate = time.perf_counter()
    try:
        result = answer_question(question_text, chunks)
    except RuntimeError as exc:
        err_msg = str(exc)
        if "rate limit" in err_msg.lower():
            raise HTTPException(status_code=429, detail=err_msg)
        if "timed out" in err_msg.lower():
            raise HTTPException(status_code=504, detail=err_msg)
        if "unavailable" in err_msg.lower() or "overloaded" in err_msg.lower():
            raise HTTPException(status_code=503, detail=err_msg)
        raise HTTPException(status_code=502, detail=f"Answer generation failed: {exc}")
    except Exception as exc:
        logger.error("Unhandled error in answer_question: %s", exc)
        raise HTTPException(status_code=502, detail=f"Answer generation failed: {exc}")
    t_generate_ms = (time.perf_counter() - t0_generate) * 1000

    # 4. Response formatting & citation assembly
    t0_format = time.perf_counter()
    response = QuestionResponse(
        found=result["found"],
        answer=result["answer"],
        sources=[
            QuestionSource(
                page_number=c["page_number"],
                chunk_id=c["chunk_id"],
                snippet=_snippet(c["text"]),
                text=" ".join(c["text"].split()),
                score=c["score"],
                top_offset=0,  # exact on-page position comes with layout analysis (Phase 5)
                bboxes=c.get("bboxes", []),
            )
            for c in result["sources"]
        ],
    )

    # Record in history (even not-found queries, so history stays useful)
    page_numbers = sorted({s.page_number for s in response.sources})
    add_to_history(
        HistoryEntry(
            question=question_text,
            asked_at=datetime.now().strftime("Today · %H:%M"),
            pages=page_numbers,
            document_id=document_id,
        )
    )
    t_format_ms = (time.perf_counter() - t0_format) * 1000

    t_total_ms = (time.perf_counter() - t_start) * 1000

    logger.info(
        "\nQA Performance [%s]:\n"
        "  - Embedding: %.2f ms\n"
        "  - Qdrant retrieval: %.2f ms (%d chunks retrieved)\n"
        "  - LLM generation: %.2f ms (found=%s)\n"
        "  - Citation/format: %.2f ms\n"
        "  - Total backend: %.2f ms",
        document_id,
        t_embed_ms,
        t_retrieval_ms,
        len(chunks),
        t_generate_ms,
        result["found"],
        t_format_ms,
        t_total_ms,
    )

    return response