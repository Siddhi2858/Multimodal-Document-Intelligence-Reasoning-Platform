"""
ingestion/chunker.py
--------------------
Step 3 of Phase 3: split page text into overlapping chunks.

Each chunk keeps its document_id and page_number, so every answer
can later be traced back to a page (this is what makes citations work).

Chunks never cross page boundaries. That keeps citations exact.
"""

import os
import re

CHUNK_SIZE_WORDS = 120      # target words per chunk (chosen after the Phase 3 retrieval experiments)
CHUNK_OVERLAP_WORDS = 20    # words shared between neighbouring chunks
MIN_CHUNK_WORDS = 15        # drop tiny leftovers (page numbers, headers)
FIGURE_PREFIX = "Figure labels: "   # tells the reader (and the LLM) the text came from inside a picture
# Figure text is a list of short labels, not prose: small, focused chunks match a question better
# than one 120-word blur of many boxes. Override with  FIGURE_CHUNK_WORDS=80  to experiment.
FIGURE_CHUNK_WORDS = int(os.getenv("FIGURE_CHUNK_WORDS", "40"))


def clean_text(text: str) -> str:
    """Fix common PDF extraction problems."""
    # Join words split by a hyphen at a line end: "Ran-\ndom" -> "Random"
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    # Turn remaining line breaks into spaces
    text = re.sub(r"\s*\n\s*", " ", text)
    # Collapse repeated spaces
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def merge_bboxes(bboxes: list[list[float]], max_boxes: int = 10) -> list[list[float]]:
    """Merge vertically adjacent or overlapping bounding boxes and limit count."""
    if not bboxes:
        return []
    unique_boxes = []
    seen = set()
    for b in bboxes:
        if not b or len(b) != 4:
            continue
        key = tuple(round(float(v), 1) for v in b)
        if key not in seen:
            seen.add(key)
            unique_boxes.append([round(float(v), 1) for v in b])

    merged = []
    for b in unique_boxes:
        if not merged:
            merged.append(list(b))
            continue
        prev = merged[-1]
        x_overlap = min(prev[2], b[2]) - max(prev[0], b[0])
        y_dist = b[1] - prev[3]
        if x_overlap > 0.4 * min(prev[2] - prev[0], b[2] - b[0]) and -2 <= y_dist <= 8:
            prev[0] = min(prev[0], b[0])
            prev[1] = min(prev[1], b[1])
            prev[2] = max(prev[2], b[2])
            prev[3] = max(prev[3], b[3])
        else:
            merged.append(list(b))
    return merged[:max_boxes]


def chunk_page_with_bboxes(
    text: str,
    blocks: list[dict],
    chunk_size: int = CHUNK_SIZE_WORDS,
    overlap: int = CHUNK_OVERLAP_WORDS,
) -> list[tuple[str, list[list[float]]]]:
    """Split page text into chunks and map each chunk to source bounding boxes."""
    words = clean_text(text).split()
    if not words:
        return []

    block_word_map: list[list[float]] = []
    for b in blocks or []:
        b_text = clean_text(b.get("text", ""))
        bbox = b.get("bbox")
        if not bbox:
            continue
        for _ in b_text.split():
            block_word_map.append(bbox)

    step = chunk_size - overlap
    start = 0
    chunks: list[tuple[str, list[list[float]]]] = []

    while start < len(words):
        piece_words = words[start : start + chunk_size]
        if len(piece_words) >= MIN_CHUNK_WORDS or not chunks:
            piece_text = " ".join(piece_words)
            candidate_boxes = []
            if block_word_map and start < len(block_word_map):
                candidate_boxes = block_word_map[start : min(start + chunk_size, len(block_word_map))]

            if not candidate_boxes and blocks:
                for b in blocks:
                    b_txt = b.get("text", "")
                    bbox = b.get("bbox")
                    if bbox and any(w in b_txt for w in piece_words[:5] + piece_words[-5:]):
                        candidate_boxes.append(bbox)

            merged = merge_bboxes(candidate_boxes, max_boxes=10)
            chunks.append((piece_text, merged))

        if start + chunk_size >= len(words):
            break
        start += step

    return chunks


def chunk_page(
    text: str,
    chunk_size: int = CHUNK_SIZE_WORDS,
    overlap: int = CHUNK_OVERLAP_WORDS,
) -> list[str]:
    """Split one page's text into overlapping word-based chunks."""
    pairs = chunk_page_with_bboxes(text, [], chunk_size=chunk_size, overlap=overlap)
    return [p[0] for p in pairs]


def chunk_figure(text: str, max_words: int = FIGURE_CHUNK_WORDS) -> list[str]:
    """
    Split figure text (one label fragment per line, see ocr/figures.py) into chunks of about
    max_words words. A fragment is never cut in half; the last fragment of a chunk is repeated
    at the start of the next one (overlap). Fragments are joined with ' | '.
    """
    fragments = [" ".join(line.split()) for line in text.split("\n") if line.strip()]
    chunks: list[list[str]] = []
    current: list[str] = []
    count = 0
    for fragment in fragments:
        size = len(fragment.split())
        if current and count + size > max_words:
            chunks.append(current)
            current = current[-1:]
            count = len(current[0].split())
        current.append(fragment)
        count += size
    if current:
        chunks.append(current)
    return [" | ".join(parts) for parts in chunks]


# Step 4: Context-enriched chunks switchable via environment variable
ENABLE_ENRICHED_CHUNKS = os.getenv("ENABLE_ENRICHED_CHUNKS", "true").lower() in ("true", "1", "yes")


def _detect_doc_title(pages: list[dict]) -> str:
    """Extract candidate document title from the first page text blocks."""
    if not pages:
        return ""
    blocks = pages[0].get("blocks") or []
    for b in blocks[:3]:
        text = b.get("text", "").strip()
        # Look for the primary title block
        if len(text) > 15 and not text.lower().startswith(("issn", "doi", "vol.", "arxiv", "page")):
            return text.split("\n")[0].strip()
    return ""


def _detect_headings_and_captions(pages: list[dict]) -> tuple[dict[int, list[str]], dict[int, list[str]]]:
    """
    Extract section headings per page and figure captions per page.
    Returns:
        (page_headings: {page_no: [headings]}, page_captions: {page_no: [captions]})
    """
    page_headings: dict[int, list[str]] = {}
    page_captions: dict[int, list[str]] = {}
    current_heading = ""

    heading_pat = re.compile(r"^(?:[IVXLCDM]+\.|\d+\.|[A-Z]\.)\s+[A-Z]", re.UNICODE)
    caption_pat = re.compile(r"^Fig(?:ure)?\.?\s*\d+", re.IGNORECASE)

    for page in pages:
        p_num = page["page_number"]
        page_headings[p_num] = []
        page_captions[p_num] = []

        for b in page.get("blocks") or []:
            text = b.get("text", "").strip()
            if not text:
                continue

            if caption_pat.match(text):
                page_captions[p_num].append(text)
            elif heading_pat.match(text) or text in ("Abstract", "References", "Index Terms"):
                current_heading = text.split("\n")[0].strip()
                page_headings[p_num].append(current_heading)

        # If page had no explicit heading defined, inherit the latest active heading
        if not page_headings[p_num] and current_heading:
            page_headings[p_num].append(current_heading)

    return page_headings, page_captions


def chunk_document(document_id: str, pages: list[dict]) -> list[dict]:
    """
    Turn the output of parse_pdf() into a flat list of chunks:
        {"chunk_id": "doc1-p4-c2", "document_id": "doc1",
         "page_number": 4, "source": "native", "text": "...", "index_text": "..."}
    Text found inside figures becomes extra chunks with source "figure_ocr".
    If ENABLE_ENRICHED_CHUNKS is true, 'index_text' includes document title,
    section headings, and figure captions for indexing and BM25, while 'text'
    remains the pure original chunk text for citations and LLM context.
    """
    all_chunks: list[dict] = []
    doc_title = _detect_doc_title(pages) if ENABLE_ENRICHED_CHUNKS else ""
    page_headings, page_captions = _detect_headings_and_captions(pages) if ENABLE_ENRICHED_CHUNKS else ({}, {})

    for page in pages:
        if page.get("needs_ocr"):
            continue  # nothing to chunk until Phase 4 (OCR)

        p_num = page["page_number"]
        headings = page_headings.get(p_num, [])
        heading_prefix = headings[0] if headings else ""

        pieces = chunk_page_with_bboxes(page["text"], page.get("blocks", []))
        for i, (piece, bboxes) in enumerate(pieces, start=1):
            if ENABLE_ENRICHED_CHUNKS:
                ctx_parts = []
                if doc_title:
                    ctx_parts.append(doc_title)
                if heading_prefix:
                    ctx_parts.append(heading_prefix)
                index_text = " | ".join(ctx_parts) + "\n" + piece if ctx_parts else piece
            else:
                index_text = piece

            all_chunks.append(
                {
                    "chunk_id": f"{document_id}-p{page['page_number']}-c{i}",
                    "document_id": document_id,
                    "page_number": page["page_number"],
                    "source": page.get("source", "native"),   # "native" text layer or "ocr"
                    "text": piece,
                    "index_text": index_text,
                    "bboxes": bboxes,
                }
            )

        # Text read inside figures: its own chunks, so labels stay together and do not dilute page text.
        captions = page_captions.get(p_num, [])
        for f, figure in enumerate(page.get("figures") or [], start=1):
            caption_text = captions[f - 1] if (f - 1) < len(captions) else (captions[0] if captions else "")
            fig_bbox = [round(float(v), 1) for v in figure["bbox"]] if figure.get("bbox") else []
            fig_boxes = [fig_bbox] if fig_bbox else []

            for i, piece in enumerate(chunk_figure(figure["text"]), start=1):
                raw_chunk = FIGURE_PREFIX + piece
                if ENABLE_ENRICHED_CHUNKS:
                    fig_ctx = []
                    if doc_title:
                        fig_ctx.append(doc_title)
                    if caption_text:
                        fig_ctx.append(caption_text)
                    elif heading_prefix:
                        fig_ctx.append(heading_prefix)
                    index_text = " | ".join(fig_ctx) + "\n" + raw_chunk if fig_ctx else raw_chunk
                else:
                    index_text = raw_chunk

                all_chunks.append(
                    {
                        "chunk_id": f"{document_id}-p{page['page_number']}-f{f}-c{i}",
                        "document_id": document_id,
                        "page_number": page["page_number"],
                        "source": "figure_ocr",
                        "text": raw_chunk,
                        "index_text": index_text,
                        "bboxes": fig_boxes,
                    }
                )

    return all_chunks


if __name__ == "__main__":
    # Manual test:  python -m ingestion.chunker path/to/file.pdf
    import sys
    from collections import Counter
    from pathlib import Path

    from ingestion.pdf_parser import parse_pdf

    if len(sys.argv) < 2:
        print("Usage: python -m ingestion.chunker <path-to-pdf>")
        sys.exit(1)

    pdf = Path(sys.argv[1])
    chunks = chunk_document(pdf.stem.lower(), parse_pdf(pdf))

    print(f"Total chunks: {len(chunks)}")
    per_page = Counter(c["page_number"] for c in chunks)
    for page_no in sorted(per_page):
        print(f"  page {page_no}: {per_page[page_no]} chunks")

    sizes = [len(c["text"].split()) for c in chunks]
    print(f"Words per chunk: min={min(sizes)}, max={max(sizes)}, avg={sum(sizes)//len(sizes)}")

    print("\n--- Sample chunk ---")
    sample = chunks[min(1, len(chunks) - 1)]
    print(sample["chunk_id"], f"(page {sample['page_number']})")
    print(sample["text"][:600])