"""
rag/briefing.py
---------------
Executive briefing generation using Gemini with file caching.
"""

import json
import logging
import os
import re
from pathlib import Path
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()
logger = logging.getLogger(__name__)

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
REQUEST_TIMEOUT_MS = 25_000

BRIEFING_PROMPT = """You are an expert executive document analyst. Given the text extracted from a document, produce a structured executive briefing in strict JSON format.

Output JSON structure:
{
  "tldr": {
    "problem": "Core problem addressed",
    "methodology": "Key approach or methods",
    "key_findings": "Primary findings and results",
    "limitations": "Stated limitations or future work"
  },
  "metrics": [
    {
      "label": "Metric name",
      "value": "Exact value as stated",
      "page": 1
    }
  ],
  "suggested_questions": [
    "Question 1",
    "Question 2",
    "Question 3",
    "Question 4"
  ],
  "mermaid": "flowchart TD\\n  A[Start] --> B[Process]\\n  B --> C[Result]"
}

Rules:
1. Return ONLY valid JSON, with NO surrounding markdown fences or text.
2. metrics: Extract 3 to 6 key quantitative metrics. The "value" must appear literally in the document, and "page" must be the 1-based page number where it appears.
3. mermaid: Return a clean Mermaid flowchart (must start with 'flowchart TD' or 'graph TD') illustrating the main workflow, architecture, or concept. Maximum 10-12 nodes. Use standard node names without special unquoted characters. Do not include markdown code block fences.
4. suggested_questions: 3 to 5 insightful, specific questions an executive or reviewer would ask.
"""

_client: genai.Client | None = None

def _get_client() -> genai.Client:
    global _client
    if _client is None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY not found in environment.")
        _client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=REQUEST_TIMEOUT_MS,
                retry_options=types.HttpRetryOptions(attempts=2, initial_delay=0.5),
            ),
        )
    return _client

def _clean_json_text(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()

def _clean_mermaid(mermaid_str: str) -> str:
    m = _clean_json_text(mermaid_str).strip()
    if not (m.startswith("flowchart") or m.startswith("graph")):
        m = "flowchart TD\n" + m
    return m

def generate_briefing(document_id: str, pages: list[dict], refresh: bool = False) -> dict:
    storage_dir = Path(__file__).resolve().parent.parent / "storage" / "briefings"
    storage_dir.mkdir(parents=True, exist_ok=True)
    cache_path = storage_dir / f"{document_id}.json"

    if cache_path.exists() and not refresh:
        try:
            return json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception as e:
            logger.warning(f"Error reading briefing cache: {e}")

    # Build sampled text (~12k words max)
    sampled_lines = []
    total_pages = len(pages)
    for p in pages:
        p_num = p.get("page_number", 1)
        p_text = p.get("text", "")
        # Limit per page to keep total within reasonable bounds
        words = p_text.split()
        if len(words) > 1200:
            words = words[:1200]
        sampled_lines.append(f"--- PAGE {p_num} ---\n" + " ".join(words))

    full_context = "\n\n".join(sampled_lines)
    words = full_context.split()
    if len(words) > 12000:
        full_context = " ".join(words[:12000])

    client = _get_client()
    contents = [
        types.Content(role="user", parts=[
            types.Part.from_text(text=f"{BRIEFING_PROMPT}\n\nDOCUMENT TEXT:\n{full_context}")
        ])
    ]

    for attempt in range(2):
        try:
            response = client.models.generate_content(
                model=MODEL,
                contents=contents,
                config=types.GenerateContentConfig(
                    temperature=0.1,
                    max_output_tokens=2500,
                    response_mime_type="application/json"
                )
            )
            raw = response.text or "{}"
            data = json.loads(_clean_json_text(raw))
            if "mermaid" in data and isinstance(data["mermaid"], str):
                data["mermaid"] = _clean_mermaid(data["mermaid"])
            
            # Cache result
            cache_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            return data
        except Exception as e:
            logger.warning(f"Briefing generation attempt {attempt + 1} failed: {e}")
            if attempt == 1:
                return {
                    "error": f"Failed to generate briefing: {str(e)}",
                    "tldr": {"problem": "Error", "methodology": "Error", "key_findings": str(e), "limitations": ""},
                    "metrics": [],
                    "suggested_questions": [],
                    "mermaid": "flowchart TD\n  Error[Generation Failed]"
                }
