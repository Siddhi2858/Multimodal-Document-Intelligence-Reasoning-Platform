"""
data/pages.py
-------------
Per-document page classification data.

Each page record contains:
  page_number    – 1-indexed page number
  page_type      – dominant layout class
  probabilities  – model confidence scores for each class
  used_ocr       – True if optical character recognition was applied

For documents that have been ingested, real layout classifications from
storage/parsed/<document_id>.json are returned.
For the specimen document (doc-1), pre-defined historical data is returned.
All other unparsed documents fall back to generate_pages(page_count).
"""

import json
import logging
from pathlib import Path

from models.page import PageRecord, PageProbabilities

logger = logging.getLogger(__name__)

PARSED_DIR = Path(__file__).resolve().parent.parent / "storage" / "parsed"

# ---------------------------------------------------------------------------
# Detailed page data for doc-1 (matches frontend mockPages.ts)
# ---------------------------------------------------------------------------

def _build_doc1_pages() -> list[PageRecord]:
    pages: list[PageRecord] = []

    for idx in range(20):
        num = idx + 1
        page_type = "text_heavy"
        used_ocr = False
        probs = PageProbabilities(
            text_heavy=0.86, table=0.04, figure=0.03, mixed=0.07
        )

        if num == 1:
            page_type = "mixed"
            probs = PageProbabilities(
                text_heavy=0.22, table=0.08, figure=0.15, mixed=0.55
            )
        elif num in (4, 9):
            page_type = "figure"
            probs = PageProbabilities(
                text_heavy=0.12, table=0.08, figure=0.74, mixed=0.06
            )
        elif num in (8, 14):
            page_type = "table"
            probs = PageProbabilities(
                text_heavy=0.08, table=0.81, figure=0.04, mixed=0.07
            )
        elif num in (12, 16):
            page_type = "mixed"
            probs = PageProbabilities(
                text_heavy=0.25, table=0.20, figure=0.15, mixed=0.40
            )

        if num >= 18:
            used_ocr = True
            if num == 19:
                page_type = "table"
                probs = PageProbabilities(
                    text_heavy=0.15, table=0.77, figure=0.03, mixed=0.05
                )
            else:
                page_type = "text_heavy"
                probs = PageProbabilities(
                    text_heavy=0.84, table=0.05, figure=0.03, mixed=0.08
                )

        pages.append(
            PageRecord(
                page_number=num,
                page_type=page_type,
                probabilities=probs,
                used_ocr=used_ocr,
                width=612.0,
                height=792.0,
            )
        )

    return pages


DOC1_PAGES: list[PageRecord] = _build_doc1_pages()


# ---------------------------------------------------------------------------
# Generic page generator for any other document
# ---------------------------------------------------------------------------

def generate_pages(page_count: int) -> list[PageRecord]:
    """
    Return a simple page list for a document that has no detailed data.
    Alternates between text_heavy and mixed to look realistic.
    """
    pages: list[PageRecord] = []

    for idx in range(page_count):
        num = idx + 1
        if num % 7 == 0:
            page_type = "table"
            probs = PageProbabilities(
                text_heavy=0.10, table=0.78, figure=0.05, mixed=0.07
            )
        elif num % 5 == 0:
            page_type = "figure"
            probs = PageProbabilities(
                text_heavy=0.10, table=0.06, figure=0.75, mixed=0.09
            )
        elif num % 3 == 0:
            page_type = "mixed"
            probs = PageProbabilities(
                text_heavy=0.28, table=0.15, figure=0.18, mixed=0.39
            )
        else:
            page_type = "text_heavy"
            probs = PageProbabilities(
                text_heavy=0.85, table=0.05, figure=0.03, mixed=0.07
            )

        pages.append(
            PageRecord(
                page_number=num,
                page_type=page_type,
                probabilities=probs,
                used_ocr=(num >= page_count - 2),
                width=612.0,
                height=792.0,
            )
        )

    return pages


def get_pages_for_document(document_id: str, page_count: int) -> list[PageRecord]:
    """
    Return detailed or generated page data for a given document.
    Prioritizes real layout analysis results from storage/parsed/<document_id>.json.
    """
    if document_id == "doc-1":
        return DOC1_PAGES

    parsed_path = PARSED_DIR / f"{document_id}.json"
    if parsed_path.exists():
        try:
            data = json.loads(parsed_path.read_text(encoding="utf-8"))
            parsed_pages = data.get("pages", [])
            records: list[PageRecord] = []

            for p in parsed_pages:
                page_num = p.get("page_number", len(records) + 1)
                raw_probs = p.get("probabilities")
                page_type = p.get("page_type")
                used_ocr = (p.get("source") == "ocr") or bool(p.get("ocr_applied"))

                if raw_probs and page_type:
                    probs = PageProbabilities(
                        text_heavy=float(raw_probs.get("text_heavy", 0.70)),
                        table=float(raw_probs.get("table", 0.10)),
                        figure=float(raw_probs.get("figure", 0.10)),
                        mixed=float(raw_probs.get("mixed", 0.10)),
                    )
                else:
                    # Fallback heuristic if not classified
                    if p.get("figures"):
                        page_type = "figure"
                        probs = PageProbabilities(text_heavy=0.2, table=0.1, figure=0.6, mixed=0.1)
                    else:
                        page_type = "text_heavy"
                        probs = PageProbabilities(text_heavy=0.8, table=0.05, figure=0.05, mixed=0.1)

                records.append(
                    PageRecord(
                        page_number=page_num,
                        page_type=page_type,
                        probabilities=probs,
                        used_ocr=used_ocr,
                        width=float(p.get("width") or 612.0),
                        height=float(p.get("height") or 792.0),
                    )
                )

            if records:
                return records
        except Exception as exc:
            logger.warning("Could not read parsed pages for %s: %s", document_id, exc)

    return generate_pages(page_count)
