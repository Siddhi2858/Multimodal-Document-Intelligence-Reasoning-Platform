"""
layout/chunker.py
-----------------
Region-Aware and Reading-Order Chunking for Phase 5.

Extends the ingestion chunking architecture to be layout-aware:
- Chunks text grouped by detected layout regions in natural reading order.
- Keeps tables and lists structured rather than blending them into body columns.
- Preserves titles, figure/chart captions, and footnotes.
- Enforces within-region and within-column chunk boundaries.
- Retains rich layout metadata:
    document_id, page_number, chunk_id, region_ids, region_labels,
    page_type, bounding_boxes, reading_order
- Fully backward compatible: falls back to classic chunking if layout is disabled or missing.
"""

import logging
import os
import re
from typing import Any, Sequence

from ingestion.chunker import (
    CHUNK_SIZE_WORDS,
    CHUNK_OVERLAP_WORDS,
    MIN_CHUNK_WORDS,
    FIGURE_PREFIX,
    FIGURE_CHUNK_WORDS,
    clean_text,
    chunk_page,
    chunk_figure,
)

logger = logging.getLogger(__name__)

EXCLUDE_HEADERS_FOOTERS = os.getenv("LAYOUT_EXCLUDE_HEADERS_FOOTERS", "0") == "1"


def chunk_layout_region(
    text: str,
    region: dict[str, Any],
    chunk_size: int = CHUNK_SIZE_WORDS,
    overlap: int = CHUNK_OVERLAP_WORDS,
) -> list[dict[str, Any]]:
    """
    Chunk text within a specific layout region.
    Small regions (titles, captions) form a single chunk.
    Large regions (long paragraphs, multi-paragraph text) are split with overlap.
    """
    cleaned = clean_text(text)
    words = cleaned.split()
    if not words:
        return []

    label = region.get("label", "text").lower()

    # If it's a title, caption, or short section header, keep it whole
    if label in ("doc_title", "paragraph_title", "table_title", "figure_title", "chart_title"):
        return [{
            "text": cleaned,
            "word_count": len(words),
        }]

    # If it's a table, prefix to maintain context for retrieval
    prefix = ""
    if label == "table":
        prefix = "Table data: "

    # Split with standard sliding window
    chunks: list[dict[str, Any]] = []
    step = max(1, chunk_size - overlap)
    start = 0

    while start < len(words):
        piece = words[start : start + chunk_size]
        if len(piece) >= MIN_CHUNK_WORDS or not chunks:
            chunk_str = prefix + " ".join(piece) if (prefix and start == 0) else " ".join(piece)
            chunks.append({
                "text": chunk_str,
                "word_count": len(piece),
            })
        if start + chunk_size >= len(words):
            break
        start += step

    return chunks


def chunk_document_layout_aware(
    document_id: str,
    pages: list[dict[str, Any]],
    chunk_size: int = CHUNK_SIZE_WORDS,
    overlap: int = CHUNK_OVERLAP_WORDS,
) -> list[dict[str, Any]]:
    """
    Turn parsed and layout-analyzed pages into a list of region-aware chunks.
    If a page does not have 'layout_regions', it is chunked using the original
    chunker logic to preserve full backward compatibility.
    """
    all_chunks: list[dict[str, Any]] = []

    for page in pages:
        if page.get("needs_ocr"):
            continue

        page_num = page.get("page_number", 1)
        page_type = page.get("page_type", "text_heavy")
        layout_regions = page.get("layout_regions")

        # If layout detection wasn't run on this page, fall back cleanly
        if not layout_regions:
            pieces = chunk_page(page.get("text", ""), chunk_size=chunk_size, overlap=overlap)
            for i, piece in enumerate(pieces, start=1):
                all_chunks.append({
                    "chunk_id": f"{document_id}-p{page_num}-c{i}",
                    "document_id": document_id,
                    "page_number": page_num,
                    "source": page.get("source", "native"),
                    "text": piece,
                    "page_type": page_type,
                    "region_ids": [],
                    "region_labels": [],
                    "reading_order": i,
                    "bounding_boxes": [],
                })

            for f, figure in enumerate(page.get("figures") or [], start=1):
                for i, piece in enumerate(chunk_figure(figure.get("text", "")), start=1):
                    all_chunks.append({
                        "chunk_id": f"{document_id}-p{page_num}-f{f}-c{i}",
                        "document_id": document_id,
                        "page_number": page_num,
                        "source": "figure_ocr",
                        "text": FIGURE_PREFIX + piece,
                        "page_type": page_type,
                        "region_ids": [],
                        "region_labels": ["figure"],
                        "reading_order": i,
                        "bounding_boxes": [figure.get("bbox", [])],
                    })
            continue

        # Layout-aware chunking
        chunk_idx = 1
        for region in layout_regions:
            label = region.get("label", "text").lower()

            # Skip repetitive headers/footers only if explicitly enabled
            if EXCLUDE_HEADERS_FOOTERS and label in ("header", "footer", "header_image", "footer_image"):
                continue

            region_text = region.get("text", "").strip()
            if not region_text:
                continue

            region_id = region.get("region_id", f"{document_id}-p{page_num}-r{chunk_idx}")
            pdf_bbox = region.get("pdf_bbox") or region.get("bbox") or []
            reading_order = region.get("reading_order", chunk_idx)

            sub_chunks = chunk_layout_region(
                text=region_text,
                region=region,
                chunk_size=chunk_size,
                overlap=overlap,
            )

            for sub in sub_chunks:
                all_chunks.append({
                    "chunk_id": f"{document_id}-p{page_num}-c{chunk_idx}",
                    "document_id": document_id,
                    "page_number": page_num,
                    "source": page.get("source", "native"),
                    "text": sub["text"],
                    "page_type": page_type,
                    "region_ids": [region_id],
                    "region_labels": [label],
                    "reading_order": reading_order,
                    "bounding_boxes": [pdf_bbox] if pdf_bbox else [],
                })
                chunk_idx += 1

        # Figure OCR chunks (if any figures have embedded text that was read)
        for f, figure in enumerate(page.get("figures") or [], start=1):
            for i, piece in enumerate(chunk_figure(figure.get("text", "")), start=1):
                all_chunks.append({
                    "chunk_id": f"{document_id}-p{page_num}-f{f}-c{i}",
                    "document_id": document_id,
                    "page_number": page_num,
                    "source": "figure_ocr",
                    "text": FIGURE_PREFIX + piece,
                    "page_type": page_type,
                    "region_ids": [f"fig-{f}"],
                    "region_labels": ["figure"],
                    "reading_order": 990 + i,
                    "bounding_boxes": [figure.get("bbox", [])],
                })

    return all_chunks
