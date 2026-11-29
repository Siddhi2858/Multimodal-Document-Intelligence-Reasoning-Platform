"""
ingestion/pipeline.py
---------------------
Runs the ingestion chain for one PDF:

    parse_pdf (+OCR for scans) -> [optional PP-DocLayout-L layout detection] ->
    chunk_document (standard or layout-aware) -> embed -> add_chunks (Qdrant)

It saves the parsed pages, including text-block positions, OCR confidence,
and layout regions/classifications, to storage/parsed/<document_id>.json.

Layout detection is controlled by:
    - parameter layout: bool | None (if None, reads ENABLE_LAYOUT_DETECTION env)
    - defaults to False for 100% backward compatibility
"""

import json
import logging
import re
import time
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image

from ingestion.chunker import chunk_document
from ingestion.pdf_parser import parse_pdf
from retrieval.embedder import embed
from retrieval.vector_store import add_chunks, delete_document
from layout.config import get_layout_config
from layout.chunker import chunk_document_layout_aware

logger = logging.getLogger(__name__)

PARSED_DIR = Path(__file__).resolve().parent.parent / "storage" / "parsed"


class _SafeEncoder(json.JSONEncoder):
    """Fall back to str() for any type that standard json cannot serialize."""
    def default(self, obj: Any) -> Any:
        try:
            return super().default(obj)
        except TypeError:
            # Pydantic models, numpy types, etc.
            if hasattr(obj, "model_dump"):
                return obj.model_dump()
            return str(obj)

PARSED_DIR = Path(__file__).resolve().parent.parent / "storage" / "parsed"


def make_document_id(pdf_path: str | Path) -> str:
    """URL-safe id from the filename: 'Research Paper.pdf' -> 'research-paper'."""
    stem = Path(pdf_path).stem.lower()
    return re.sub(r"[^a-z0-9]+", "-", stem).strip("-")


def save_parsed_pages(document_id: str, filename: str, pages: list[dict]) -> Path:
    PARSED_DIR.mkdir(parents=True, exist_ok=True)
    path = PARSED_DIR / f"{document_id}.json"
    path.write_text(
        json.dumps(
            {"document_id": document_id, "filename": filename, "pages": pages},
            ensure_ascii=False,
            indent=2,
            cls=_SafeEncoder,
        ),
        encoding="utf-8",
    )
    return path


def _run_layout_pipeline_on_pages(
    pdf_path: Path,
    document_id: str,
    pages: list[dict[str, Any]],
) -> tuple[float, int]:
    """
    Apply PP-DocLayout-L detection, OCR-association, reading order sorting,
    and page-level classification across all pages of the document.
    """
    from layout.detector import get_layout_detector
    from layout.classifier import derive_page_classification
    from layout.ocr_association import associate_ocr_with_layout, sort_reading_order

    layout_config = get_layout_config()
    detector = get_layout_detector()
    total_layout_seconds = 0.0
    detected_pages_count = 0

    with pymupdf.open(pdf_path) as doc:
        for idx, page_record in enumerate(pages):
            if page_record.get("needs_ocr") and not page_record.get("ocr_applied"):
                continue  # cannot analyze unreadable scan

            page_num = page_record["page_number"]
            doc_page = doc[idx] if idx < len(doc) else None
            if doc_page is None:
                continue

            try:
                pix = doc_page.get_pixmap(dpi=layout_config.dpi)
                pil_img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

                detection_res = detector.detect_page(
                    image=pil_img,
                    page_number=page_num,
                    document_id=document_id,
                    pdf_page_width=page_record.get("width"),
                    pdf_page_height=page_record.get("height"),
                    save_annotated=layout_config.save_annotated,
                )

                total_layout_seconds += detection_res.get("detection_seconds", 0.0)

                # Associate blocks and sort reading order
                associated = associate_ocr_with_layout(
                    blocks=page_record.get("blocks", []),
                    regions=detection_res.get("regions", []),
                    page_width_pt=page_record.get("width", 612.0),
                    page_height_pt=page_record.get("height", 792.0),
                )
                ordered_regions = sort_reading_order(
                    regions=associated,
                    page_width_pt=page_record.get("width", 612.0),
                    page_height_pt=page_record.get("height", 792.0),
                )

                # Page-level classification derived from region detections
                classification = derive_page_classification(
                    regions=ordered_regions,
                    page_width=page_record.get("width", 612.0),
                    page_height=page_record.get("height", 792.0),
                    native_char_count=page_record.get("char_count", 0),
                    has_figures=bool(page_record.get("figures")),
                )

                # Enrich the page record
                page_record["layout_regions"] = ordered_regions
                page_record["page_type"] = classification["page_type"]
                page_record["page_type_verbose"] = classification["page_type_verbose"]
                page_record["probabilities"] = classification["probabilities"]   # already a plain dict
                page_record["layout_classification"] = classification            # all values now JSON-serializable
                page_record["annotated_image_path"] = detection_res.get("annotated_image_path")
                page_record["layout_seconds"] = detection_res.get("detection_seconds")
                detected_pages_count += 1

            except Exception as exc:
                logger.exception("Layout detection failed on page %d: %s", page_num, exc)
                page_record["layout_error"] = str(exc)

    return round(total_layout_seconds, 2), detected_pages_count


def ingest_pdf(
    pdf_path: str | Path,
    document_id: str | None = None,
    ocr: bool = True,
    layout: bool | None = None,
) -> dict[str, Any]:
    """
    Process one PDF end to end and return a summary.

    Parameters:
        pdf_path: Path to the input PDF file.
        document_id: Unique slug for the document (auto-generated if None).
        ocr: Whether to run OCR on scanned pages or figures.
        layout: Whether to run PP-DocLayout-L layout detection.
                If None, defaults to ENABLE_LAYOUT_DETECTION environment setting (default False).
    """
    started = time.time()
    pdf_path = Path(pdf_path)
    document_id = document_id or make_document_id(pdf_path)

    layout_config = get_layout_config()
    should_run_layout = layout if layout is not None else layout_config.enabled

    # Step 1: Parse PDF (+ OCR for scanned pages)
    pages = parse_pdf(pdf_path, ocr=ocr)

    ocr_pages = [p for p in pages if p["source"] == "ocr"]
    pending = [p for p in pages if p["needs_ocr"]]

    # Step 2: Layout detection (PP-DocLayout-L + Reading Order + Page Classification)
    layout_seconds = 0.0
    layout_pages_count = 0
    if should_run_layout:
        logger.info("Executing PP-DocLayout-L layout detection on %d pages of %s...", len(pages), document_id)
        layout_seconds, layout_pages_count = _run_layout_pipeline_on_pages(pdf_path, document_id, pages)
        chunks = chunk_document_layout_aware(document_id, pages)
    else:
        chunks = chunk_document(document_id, pages)

    if not chunks:
        if pending:
            reason = next((p["ocr_error"] for p in pending if p["ocr_error"]), "OCR could not run")
            raise ValueError(
                f"{len(pending)} scanned page(s) need OCR, but it could not run: {reason.splitlines()[0]}"
            )
        raise ValueError("No text could be found in this PDF.")

    # Step 3: Embed chunks (using index_text which includes title/section context if enabled)
    vectors = embed([c.get("index_text", c["text"]) for c in chunks])

    # Step 4: Index into Qdrant
    delete_document(document_id)  # avoid stale chunks from an older upload
    add_chunks(chunks, vectors)

    # Step 5: Save parsed pages to disk for layout viewer and inspection
    save_parsed_pages(document_id, pdf_path.name, pages)

    confidences = [p["ocr_confidence"] for p in ocr_pages if p["ocr_confidence"] is not None]

    return {
        "document_id": document_id,
        "page_count": len(pages),
        "chunk_count": len(chunks),
        "ocr_pages": [p["page_number"] for p in ocr_pages],
        "ocr_pending": [p["page_number"] for p in pending],
        "ocr_confidence": round(sum(confidences) / len(confidences), 3) if confidences else None,
        "ocr_seconds": round(sum(p["ocr_seconds"] or 0 for p in pages), 1),
        "figure_count": sum(len(p.get("figures") or []) for p in pages),
        "figure_chunks": sum(1 for c in chunks if c["source"] == "figure_ocr"),
        "figure_seconds": round(sum(p.get("figure_ocr_seconds") or 0 for p in pages), 1),
        "layout_applied": should_run_layout,
        "layout_pages": layout_pages_count,
        "layout_seconds": layout_seconds,
        "seconds": round(time.time() - started, 2),
    }
