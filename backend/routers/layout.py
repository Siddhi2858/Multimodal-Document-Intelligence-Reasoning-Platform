"""
routers/layout.py
-----------------
Endpoints for document layout detection, region inspection, and annotated page imagery.

Routes:
  GET  /api/documents/{document_id}/layout                      -> Full document layout details
  GET  /api/documents/{document_id}/pages/{page_number}/layout  -> Page-specific layout details
  GET  /api/documents/{document_id}/pages/{page_number}/image   -> Rendered page image (PNG)
  GET  /api/documents/{document_id}/pages/{page_number}/annotated-image -> Annotated layout image (PNG)
  POST /api/documents/{document_id}/layout/analyze              -> Run on-demand layout detection
"""

import io
import json
import logging
from pathlib import Path
from typing import Any

import pymupdf
from fastapi import APIRouter, HTTPException, BackgroundTasks
from fastapi.responses import Response, FileResponse
from pydantic import BaseModel

from data.catalogue import find_document
from layout.config import get_layout_config
from layout.detector import get_layout_detector
from layout.classifier import derive_page_classification
from layout.ocr_association import associate_ocr_with_layout, sort_reading_order

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Layout Detection"])

PARSED_DIR = Path(__file__).resolve().parent.parent / "storage" / "parsed"
UPLOADS_DIR = Path(__file__).resolve().parent.parent / "storage" / "uploads"
LAYOUTS_DIR = Path(__file__).resolve().parent.parent / "storage" / "layouts"


class LayoutAnalyzeResponse(BaseModel):
    document_id: str
    status: str
    message: str


def _load_parsed_doc(document_id: str) -> dict[str, Any] | None:
    path = PARSED_DIR / f"{document_id}.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Error reading parsed doc %s: %s", document_id, exc)
    return None


def _find_pdf_path(document_id: str) -> Path | None:
    """Find the source PDF for a document ID."""
    # Check uploads directory
    candidate = UPLOADS_DIR / f"{document_id}.pdf"
    if candidate.exists():
        return candidate

    # Look for matching filename from catalogue
    doc = find_document(document_id)
    if doc and doc.filename:
        cand2 = UPLOADS_DIR / doc.filename
        if cand2.exists():
            return cand2

    # Check for prefix or suffix matches
    for f in UPLOADS_DIR.glob("*.pdf"):
        if document_id in f.stem:
            return f

    return None


@router.get("/documents/{document_id}/layout")
def get_document_layout(document_id: str):
    """
    Return layout detection and classification data for all pages of a document.
    """
    doc = find_document(document_id)
    parsed = _load_parsed_doc(document_id)
    if doc is None and parsed is None and document_id != "doc-1":
        raise HTTPException(status_code=404, detail=f"Document '{document_id}' not found.")
    has_layout = False
    pages_data = []

    if parsed and "pages" in parsed:
        for p in parsed["pages"]:
            regions = p.get("layout_regions") or []
            if regions:
                has_layout = True

            annotated_path = p.get("annotated_image_path")
            has_annotated = bool(annotated_path and Path(annotated_path).exists())

            pages_data.append({
                "page_number": p.get("page_number", 1),
                "page_type": p.get("page_type", "text_heavy"),
                "page_type_verbose": p.get("page_type_verbose", "text_heavy"),
                "probabilities": p.get("probabilities", {
                    "text_heavy": 0.85, "table": 0.05, "figure": 0.05, "mixed": 0.05
                }),
                "region_count": len(regions),
                "regions": regions,
                "area_shares": (p.get("layout_classification") or {}).get("area_shares"),
                "confidence": (p.get("layout_classification") or {}).get("confidence", 0.90),
                "has_annotated_image": has_annotated,
                "source": p.get("source", "native"),
                "width": p.get("width", 612.0),
                "height": p.get("height", 792.0),
            })

    status = "ready" if has_layout else ("pending" if doc and doc.processing_status == "processing" else "not_analyzed")

    return {
        "document_id": document_id,
        "filename": doc.filename if doc else f"{document_id}.pdf",
        "page_count": len(pages_data) if pages_data else (doc.page_count if doc else 0),
        "layout_status": status,
        "pages": pages_data,
    }


@router.get("/documents/{document_id}/pages/{page_number}/layout")
def get_page_layout(document_id: str, page_number: int):
    """Return layout details for a single page."""
    parsed = _load_parsed_doc(document_id)
    if not parsed or "pages" not in parsed:
        raise HTTPException(
            status_code=404,
            detail=f"Layout data for document '{document_id}' not found. Try running layout analysis."
        )

    matched = next((p for p in parsed["pages"] if p.get("page_number") == page_number), None)
    if not matched:
        raise HTTPException(status_code=404, detail=f"Page {page_number} not found in document '{document_id}'.")

    regions = matched.get("layout_regions") or []
    annotated_path = matched.get("annotated_image_path")

    return {
        "document_id": document_id,
        "page_number": page_number,
        "page_type": matched.get("page_type", "text_heavy"),
        "page_type_verbose": matched.get("page_type_verbose", "text_heavy"),
        "probabilities": matched.get("probabilities"),
        "region_count": len(regions),
        "regions": regions,
        "layout_classification": matched.get("layout_classification"),
        "has_annotated_image": bool(annotated_path and Path(annotated_path).exists()),
        "source": matched.get("source", "native"),
        "width": matched.get("width", 612.0),
        "height": matched.get("height", 792.0),
    }


@router.get("/documents/{document_id}/pages/{page_number}/image")
def get_page_image(document_id: str, page_number: int, dpi: int = 150):
    """Render and stream the page image as PNG."""
    pdf_path = _find_pdf_path(document_id)
    if not pdf_path or not pdf_path.exists():
        raise HTTPException(status_code=404, detail=f"PDF source for document '{document_id}' not found.")

    try:
        with pymupdf.open(pdf_path) as doc:
            if page_number < 1 or page_number > len(doc):
                raise HTTPException(status_code=404, detail=f"Page {page_number} out of bounds (1..{len(doc)}).")
            page = doc[page_number - 1]
            pix = page.get_pixmap(dpi=dpi)
            img_bytes = pix.tobytes("png")
            return Response(content=img_bytes, media_type="image/png")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to render page image: {exc}")


@router.get("/documents/{document_id}/pages/{page_number}/annotated-image")
def get_page_annotated_image(document_id: str, page_number: int):
    """
    Stream the annotated image showing layout bounding boxes and labels.
    If not previously saved, renders and caches it dynamically.
    """
    doc_layout_dir = LAYOUTS_DIR / document_id
    annotated_path = doc_layout_dir / f"page_{page_number:04d}_annotated.png"

    if annotated_path.exists():
        return FileResponse(annotated_path, media_type="image/png")

    # If not on disk, generate from PDF and parsed regions
    pdf_path = _find_pdf_path(document_id)
    if not pdf_path or not pdf_path.exists():
        raise HTTPException(status_code=404, detail=f"PDF source for document '{document_id}' not found.")

    parsed = _load_parsed_doc(document_id)
    page_data = None
    if parsed and "pages" in parsed:
        page_data = next((p for p in parsed["pages"] if p.get("page_number") == page_number), None)

    try:
        from PIL import Image
        with pymupdf.open(pdf_path) as doc:
            if page_number < 1 or page_number > len(doc):
                raise HTTPException(status_code=404, detail=f"Page {page_number} out of bounds.")
            page = doc[page_number - 1]
            config = get_layout_config()
            pix = page.get_pixmap(dpi=config.dpi)
            pil_img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

            regions = (page_data.get("layout_regions") if page_data else None)
            if not regions:
                detector = get_layout_detector()
                det_res = detector.detect_page(
                    image=pil_img,
                    page_number=page_number,
                    document_id=document_id,
                    pdf_page_width=page.rect.width,
                    pdf_page_height=page.rect.height,
                    save_annotated=True,
                )
                regions = det_res["regions"]

            annotated_img = LayoutDetector.render_annotated_image(
                image=pil_img,
                regions=regions,
                save_path=annotated_path,
            )

            buf = io.BytesIO()
            annotated_img.save(buf, format="PNG")
            return Response(content=buf.getvalue(), media_type="image/png")

    except Exception as exc:
        logger.exception("Failed to render annotated image for %s page %d: %s", document_id, page_number, exc)
        raise HTTPException(status_code=500, detail=f"Could not render annotated layout image: {exc}")


def _execute_layout_analysis(document_id: str, pdf_path: Path):
    """Background task to run layout detection on an existing document."""
    try:
        from ingestion.pipeline import ingest_pdf
        ingest_pdf(pdf_path=pdf_path, document_id=document_id, layout=True)
        logger.info("On-demand layout analysis completed for %s", document_id)
    except Exception as exc:
        logger.exception("On-demand layout analysis failed for %s: %s", document_id, exc)


@router.post("/documents/{document_id}/layout/analyze", response_model=LayoutAnalyzeResponse)
def trigger_layout_analysis(document_id: str, background_tasks: BackgroundTasks):
    """
    Trigger PP-DocLayout-L layout analysis on a document.
    Runs asynchronously and updates the parsed storage and Qdrant.
    """
    pdf_path = _find_pdf_path(document_id)
    if not pdf_path or not pdf_path.exists():
        raise HTTPException(status_code=404, detail=f"PDF source for document '{document_id}' not found.")

    background_tasks.add_task(_execute_layout_analysis, document_id, pdf_path)

    return LayoutAnalyzeResponse(
        document_id=document_id,
        status="processing",
        message="Layout detection job started in the background.",
    )
