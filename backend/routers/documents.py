"""
routers/documents.py
---------------------
Document management endpoints.

Routes:
  GET  /api/documents             → list all documents
  GET  /api/documents/{id}        → get one document
  POST /api/documents/upload      → simulate a PDF upload
  GET  /api/documents/{id}/pages  → get page-level data for a document
"""

import logging
import re
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, HTTPException, UploadFile, File

from models.document import DocumentRecord
from models.page import PageRecord
from data.catalogue import get_all_documents, find_document, add_document, update_document
from data.pages import get_pages_for_document
from ingestion.pipeline import ingest_pdf

logger = logging.getLogger(__name__)

UPLOAD_DIR = Path(__file__).resolve().parent.parent / "storage" / "uploads"
MAX_UPLOAD_MB = 50

router = APIRouter(tags=["Documents"])


# ---------------------------------------------------------------------------
# List all documents
# ---------------------------------------------------------------------------

@router.get("/documents", response_model=list[DocumentRecord])
def list_documents():
    """
    Return every document in the library.

    The frontend Library page and Dashboard both use this endpoint to
    populate their document tables.
    """
    return get_all_documents()


# ---------------------------------------------------------------------------
# Get a single document
# ---------------------------------------------------------------------------

@router.get("/documents/{document_id}", response_model=DocumentRecord)
def get_document(document_id: str):
    """
    Return one document by its ID.

    Raises 404 if the document does not exist.
    """
    document = find_document(document_id)

    if document is None:
        raise HTTPException(
            status_code=404,
            detail=f"Document '{document_id}' not found.",
        )

    return document


# ---------------------------------------------------------------------------
# Upload a PDF (real processing runs in the background)
# ---------------------------------------------------------------------------

def _process_document(document_id: str, pdf_path: Path) -> None:
    """Background job: parse -> chunk -> embed -> store, then mark the document ready."""
    try:
        summary = ingest_pdf(pdf_path, document_id=document_id)
        scanned = len(summary["ocr_pages"])
        if scanned == summary["page_count"]:
            label = "Scanned document (OCR)"
        elif scanned:
            label = f"Mixed document ({scanned} scanned page{'s' if scanned != 1 else ''}, OCR)"
        else:
            label = "Text document (not yet classified)"

        update_document(
            document_id,
            page_count=summary["page_count"],
            processing_status="ready",
            classification=label,
        )
    except Exception:
        logger.exception("Processing failed for %s", document_id)
        update_document(document_id, processing_status="failed")


@router.post("/documents/upload", response_model=DocumentRecord, status_code=201)
async def upload_document(background_tasks: BackgroundTasks, file: UploadFile = File(...)):
    """
    Accept a PDF, save it, and process it in the background.

    The response returns immediately with processing_status="processing".
    The frontend polls GET /api/documents/{id} until the status becomes
    "ready" (or "failed").

    Raises 400 for non-PDF or empty files, 413 if the file is too large.
    """
    filename = file.filename or "unknown.pdf"

    if not filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=400,
            detail="Only PDF files are supported. Please upload a .pdf file.",
        )

    contents = await file.read()

    if not contents:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(contents) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"File is larger than {MAX_UPLOAD_MB} MB.")
    if not contents.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="This file does not look like a valid PDF.")

    # URL-safe document ID from the filename
    slug = re.sub(r"[^a-z0-9]+", "-", filename.lower().removesuffix(".pdf")).strip("-")
    document_id = f"upload-{(slug or 'document')[:40]}"

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    pdf_path = UPLOAD_DIR / f"{document_id}.pdf"
    pdf_path.write_bytes(contents)

    title = filename.removesuffix(".pdf").replace("_", " ").replace("-", " ").strip()

    new_document = DocumentRecord(
        document_id=document_id,
        filename=filename,
        title=title,
        page_count=0,          # filled in when processing finishes
        processing_status="processing",
        created_at=datetime.now().strftime("%d %b %Y · %H:%M"),
        classification="Pending classification",
    )
    add_document(new_document)

    background_tasks.add_task(_process_document, document_id, pdf_path)
    return new_document


# ---------------------------------------------------------------------------
# Page-level breakdown
# ---------------------------------------------------------------------------

@router.get("/documents/{document_id}/pages", response_model=list[PageRecord])
def get_document_pages(document_id: str):
    """
    Return the page-type classification list for a document.

    For the specimen document (doc-1) this returns the detailed 20-page
    breakdown.  For any other document a reasonable set of pages is
    generated from the document's page count.

    Raises 404 if the document does not exist.
    """
    document = find_document(document_id)
    parsed_path = Path(__file__).resolve().parent.parent / "storage" / "parsed" / f"{document_id}.json"

    if document is None and not parsed_path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"Document '{document_id}' not found.",
        )

    page_count = document.page_count if document else 0
    return get_pages_for_document(document_id, page_count)


# ---------------------------------------------------------------------------
# Page image endpoint (cached PNG via PyMuPDF, zoom support)
# ---------------------------------------------------------------------------

@router.get("/documents/{document_id}/pages/{page_number}/image")
def get_page_image(document_id: str, page_number: int, zoom: float = 2.0):
    """Return a PNG render of one PDF page, cached to storage/page_images/."""
    import json
    import pymupdf
    from fastapi.responses import FileResponse

    zoom_clamped = max(1.0, min(4.0, float(zoom)))
    parsed_path = Path(__file__).resolve().parent.parent / "storage" / "parsed" / f"{document_id}.json"
    document = find_document(document_id)
    if document is None and not parsed_path.exists():
        raise HTTPException(status_code=404, detail=f"Document '{document_id}' not found.")

    uploads_dir = Path(__file__).resolve().parent.parent / "storage" / "uploads"

    pdf_candidates: list[Path] = list(uploads_dir.glob(f"{document_id}.pdf"))
    if not pdf_candidates and parsed_path.exists():
        try:
            data = json.loads(parsed_path.read_text(encoding="utf-8"))
            fname = data.get("filename", "")
            if fname:
                pdf_candidates = [uploads_dir / fname]
        except Exception:
            pass
    if not pdf_candidates:
        pdf_candidates = list(uploads_dir.glob(f"*{document_id}*.pdf"))

    pdf_path = next((p for p in pdf_candidates if p.exists()), None)
    if not pdf_path:
        raise HTTPException(status_code=404, detail="PDF file not found in uploads.")

    cache_dir = Path(__file__).resolve().parent.parent / "storage" / "page_images" / document_id
    cache_dir.mkdir(parents=True, exist_ok=True)
    zoom_tag = f"_z{int(zoom_clamped)}" if zoom_clamped != 2.0 else ""
    cache_file = cache_dir / f"page_{page_number}{zoom_tag}.png"

    if not cache_file.exists():
        doc = pymupdf.open(str(pdf_path))
        try:
            if page_number < 1 or page_number > len(doc):
                raise HTTPException(status_code=404, detail=f"Page {page_number} out of range.")
            page = doc[page_number - 1]
            mat = pymupdf.Matrix(zoom_clamped, zoom_clamped)
            pix = page.get_pixmap(matrix=mat)
            pix.save(str(cache_file))
        finally:
            doc.close()

    return FileResponse(str(cache_file), media_type="image/png")


# ---------------------------------------------------------------------------
# Page Layout endpoint (read directly from parsed JSON)
# ---------------------------------------------------------------------------

@router.get("/documents/{document_id}/pages/{page_number}/layout")
def get_page_layout_raw(document_id: str, page_number: int):
    """Return page layout blocks and figures from storage/parsed/<id>.json."""
    import json
    parsed_path = Path(__file__).resolve().parent.parent / "storage" / "parsed" / f"{document_id}.json"
    if not parsed_path.exists():
        raise HTTPException(status_code=404, detail=f"Document '{document_id}' not found.")

    try:
        data = json.loads(parsed_path.read_text(encoding="utf-8"))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read parsed document: {e}")

    pages = data.get("pages", [])
    matched_page = next((p for p in pages if p.get("page_number") == page_number), None)
    if not matched_page:
        raise HTTPException(status_code=404, detail=f"Page {page_number} not found in document.")

    return {
        "width": float(matched_page.get("width") or 612.0),
        "height": float(matched_page.get("height") or 792.0),
        "blocks": [
            {
                "bbox": [round(float(v), 1) for v in b.get("bbox", [])],
                "text": b.get("text", "")
            }
            for b in matched_page.get("blocks", []) if b.get("bbox")
        ],
        "figures": [
            {
                "bbox": [round(float(v), 1) for v in f.get("bbox", [])],
                "text": f.get("text", "")
            }
            for f in matched_page.get("figures", []) if f.get("bbox")
        ]
    }



# ---------------------------------------------------------------------------
# Executive Briefing endpoint (cached JSON)
# ---------------------------------------------------------------------------

@router.get("/documents/{document_id}/briefing")
def get_document_briefing(document_id: str, refresh: bool = False):
    """Return executive briefing JSON for a document (cached to storage/briefings/)."""
    import json
    from rag.briefing import generate_briefing

    parsed_path = Path(__file__).resolve().parent.parent / "storage" / "parsed" / f"{document_id}.json"
    document = find_document(document_id)
    if document is None and not parsed_path.exists():
        raise HTTPException(status_code=404, detail=f"Document '{document_id}' not found.")

    if not parsed_path.exists():
        raise HTTPException(status_code=404, detail=f"Parsed content for '{document_id}' not found.")

    try:
        data = json.loads(parsed_path.read_text(encoding="utf-8"))
        pages = data.get("pages", [])
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read parsed document: {e}")

    briefing = generate_briefing(document_id, pages, refresh=refresh)
    return briefing
