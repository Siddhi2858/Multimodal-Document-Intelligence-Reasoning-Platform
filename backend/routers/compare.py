"""
routers/compare.py
------------------
Cross-document comparative Q&A endpoint.
Route: POST /api/compare
"""

import logging
import os
from pathlib import Path
from pydantic import BaseModel, Field
from fastapi import APIRouter, HTTPException

from data.catalogue import find_document
from retrieval.hybrid import hybrid_search
from rag.answerer import _get_client, MODEL, REQUEST_TIMEOUT_MS
from models.qa import QuestionSource
from google.genai import types

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Compare"])

class CompareRequest(BaseModel):
    document_ids: list[str] = Field(..., min_length=2, max_length=3)
    question: str = Field(..., min_length=3)

class CompareResponse(BaseModel):
    found: bool
    answer: str
    sources: dict[str, list[QuestionSource]]

COMPARE_SYSTEM_PROMPT = """You are a rigorous comparative document analyst. You will be provided with retrieved passages from multiple documents labelled [Doc A: Title], [Doc B: Title], etc.

Your task:
1. Compare how each document addresses the user's question.
2. Structure your answer primarily as a clear Markdown Table:
   - Rows: Key dimensions/criteria of comparison.
   - Columns: One column per document with citation tags like [A p.4], [B p.7].
   - If a document does not address a dimension, explicitly write "Not reported" or "Not discussed".
3. Provide a concise 2-3 sentence executive synthesis summary directly below the table.
4. If NONE of the documents contain information relevant to the question, respond with: NOT_FOUND
"""

@router.post("/compare", response_model=CompareResponse)
def compare_documents(request: CompareRequest):
    doc_ids = list(dict.fromkeys(request.document_ids))
    if len(doc_ids) < 2 or len(doc_ids) > 3:
        raise HTTPException(
            status_code=422,
            detail="Must provide 2 or 3 distinct document IDs to compare."
        )

    labels = ["A", "B", "C"]
    doc_info = []
    parsed_dir = Path(__file__).resolve().parent.parent / "storage" / "parsed"

    for idx, doc_id in enumerate(doc_ids):
        doc = find_document(doc_id)
        parsed_path = parsed_dir / f"{doc_id}.json"
        if not doc and not parsed_path.exists():
            raise HTTPException(status_code=404, detail=f"Document '{doc_id}' not found.")
        title = doc.title if doc else doc_id
        doc_info.append({
            "id": doc_id,
            "label": labels[idx],
            "title": title
        })

    # Retrieve chunks per document
    all_sources: dict[str, list[QuestionSource]] = {}
    prompt_chunks = []

    for d in doc_info:
        chunks = hybrid_search(request.question, document_id=d["id"], top_k=5)
        doc_sources: list[QuestionSource] = []
        doc_chunk_texts = []

        for c in chunks:
            doc_sources.append(
                QuestionSource(
                    page_number=c["page_number"],
                    chunk_id=c["chunk_id"],
                    snippet=c["text"][:160] + "...",
                    text=c["text"],
                    score=float(c.get("hybrid_score", c.get("score", 0.0))),
                    top_offset=float(c.get("top_offset", 0.0)),
                    bboxes=c.get("bboxes", [])
                )
            )
            doc_chunk_texts.append(f"[{d['label']} p.{c['page_number']}] {c['text']}")

        all_sources[d["id"]] = doc_sources
        prompt_chunks.append(
            f"=== DOCUMENT {d['label']}: {d['title']} ===\n" + ("\n\n".join(doc_chunk_texts) if doc_chunk_texts else "No relevant passages retrieved.")
        )

    context_str = "\n\n".join(prompt_chunks)
    client = _get_client()

    contents = [
        types.Content(
            role="user",
            parts=[types.Part.from_text(
                text=f"{COMPARE_SYSTEM_PROMPT}\n\nCONTEXT:\n{context_str}\n\nUSER QUESTION: {request.question}"
            )]
        )
    ]

    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                temperature=0.0,
                max_output_tokens=1500,
            )
        )
        answer_text = (response.text or "").strip()
    except Exception as e:
        logger.error(f"Error in comparison generation: {e}")
        raise HTTPException(status_code=500, detail=f"AI generation failed: {str(e)}")

    if not answer_text or answer_text.strip() == "NOT_FOUND":
        return CompareResponse(
            found=False,
            answer="None of the selected documents contain sufficient information to answer this comparative inquiry.",
            sources=all_sources
        )

    return CompareResponse(
        found=True,
        answer=answer_text,
        sources=all_sources
    )
