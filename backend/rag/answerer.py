"""
rag/answerer.py
---------------
Step 7 of Phase 3: generate an answer from retrieved chunks using an LLM.

Flow:
    question + retrieved chunks  ->  prompt  ->  Gemini  ->  answer

The model is told to use ONLY the provided sources. If the sources do
not contain the answer, it must reply NOT_FOUND, and we return found=False.
"""

import logging
import os
import time

from dotenv import load_dotenv
from google import genai
from google.genai import errors
from google.genai import types

load_dotenv()

logger = logging.getLogger(__name__)

# Configurable model via environment; default to verified fast and stable flash-lite model
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
MAX_TOKENS = 1000
MIN_RETRIEVAL_SCORE = 0.0  # Hard gate removed per Part A (guard keeps if not chunks)
REQUEST_TIMEOUT_MS = 15_000  # 15 seconds in milliseconds

_OLD_STRICT_PROMPT = """You answer questions about a document using ONLY the sources provided.

Rules:
- Use only information that appears in the sources. Do not use outside knowledge.
- Be concise and direct.
- After each claim, cite the page it came from like this: [page 4]. Cite using the page number as [page N], never the source number.
- If the sources do not contain the answer, reply with exactly: NOT_FOUND"""

_REVISED_PROMPT = """You answer questions about a document using ONLY the sources provided.

Rules:
- Use only information supported by the sources. Do not use outside knowledge or extrapolate.
- If the document does not discuss the specific topic, entity, model, or metric asked about, reply with exactly: NOT_FOUND. Do not substitute related models, entities, or topics.
- If the asked topic is discussed but only partially answers the question, answer with whatever the sources support and explicitly state what is missing.
- After each factual claim, cite the page number like this: [page 4]. Always cite using the document page number as [page N], never the source number.
- Reply with exactly NOT_FOUND if the sources do not contain information directly answering the question."""

STRICT_PROMPT = os.getenv("STRICT_PROMPT", "0").lower() in ("1", "true", "yes")
SYSTEM_PROMPT = _OLD_STRICT_PROMPT if STRICT_PROMPT else _REVISED_PROMPT

_client: genai.Client | None = None


def _get_client() -> genai.Client:
    """Initialize the Gemini client once with explicit timeout and retry policy."""
    global _client
    if _client is None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "GEMINI_API_KEY not found. Create backend/.env containing:\nGEMINI_API_KEY=your-key"
            )
        _client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=REQUEST_TIMEOUT_MS,
                retry_options=types.HttpRetryOptions(
                    attempts=2,  # 1 initial try + 1 retry max (prevents compounding latency)
                    initial_delay=0.5,
                    max_delay=3.0,
                    exp_base=2.0,
                    jitter=0.5,
                    http_status_codes=[429, 503],  # only retry transient rate-limits and 503
                ),
            ),
        )
    return _client


def build_context(chunks: list[dict]) -> str:
    """Format retrieved chunks as numbered sources with their page numbers."""
    blocks = [
        f"[Source {i} | page {c['page_number']}]\n{c['text']}"
        for i, c in enumerate(chunks, start=1)
    ]
    return "\n\n".join(blocks)


def answer_question(question: str, chunks: list[dict]) -> dict:
    """
    Generate an answer using Gemini from retrieved chunks.

    Returns:
        {"found": bool, "answer": str, "sources": chunks_used}
    """
    # Nothing retrieved: don't spend an LLM call.
    if not chunks:
        return {"found": False, "answer": "", "sources": []}

    t0_ctx = time.perf_counter()
    context = build_context(chunks)
    user_message = f"Sources:\n\n{context}\n\nQuestion: {question}"
    t_ctx_ms = (time.perf_counter() - t0_ctx) * 1000

    model_name = os.getenv("GEMINI_MODEL", MODEL)
    client = _get_client()

    t0_llm = time.perf_counter()
    try:
        response = client.models.generate_content(
            model=model_name,
            contents=user_message,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0,
                max_output_tokens=MAX_TOKENS,
            ),
        )
    except errors.ServerError as err:
        logger.error("Gemini server error (%s): %s", getattr(err, "code", 500), err)
        if getattr(err, "code", None) == 503:
            raise RuntimeError(
                f"The AI model '{model_name}' is temporarily unavailable or overloaded. Please try again shortly."
            ) from err
        raise RuntimeError(f"Gemini service error: {err}") from err
    except errors.ClientError as err:
        logger.error("Gemini client error (%s): %s", getattr(err, "code", 400), err)
        if getattr(err, "code", None) == 429:
            raise RuntimeError(
                "Gemini API rate limit exceeded. Please wait a moment and try again."
            ) from err
        if getattr(err, "code", None) == 404:
            raise RuntimeError(
                f"Configured model '{model_name}' was not found or is deprecated. Set GEMINI_MODEL to a valid model."
            ) from err
        raise RuntimeError(f"Gemini API request error: {err}") from err
    except Exception as err:
        err_msg = str(err)
        if "timed out" in err_msg.lower() or "timeout" in err_msg.lower():
            raise RuntimeError(
                f"Gemini request timed out after {REQUEST_TIMEOUT_MS // 1000} seconds."
            ) from err
        logger.error("Unexpected error in Gemini answer generation: %s", err)
        raise

    t_llm_ms = (time.perf_counter() - t0_llm) * 1000

    text = (response.text or "").strip()
    logger.info(
        "Gemini QA timing: context=%.2fms, LLM=%.2fms, output_len=%d chars (model=%s)",
        t_ctx_ms,
        t_llm_ms,
        len(text),
        model_name,
    )

    if not text:
        raise RuntimeError("Gemini returned an empty response (blocked or out of tokens).")

    if text.upper().startswith("NOT_FOUND"):
        return {"found": False, "answer": "", "sources": []}

    return {"found": True, "answer": text, "sources": chunks}