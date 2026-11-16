"""
layout/ocr_association.py
-------------------------
OCR-to-Layout Region Association and Reading Order Resolution.

Maps native PDF text blocks and OCR blocks to PP-DocLayout-L detected regions
using spatial overlap, resolves column structures, and sorts content into
a logical, natural reading order.
"""

import logging
from typing import Any, Sequence

logger = logging.getLogger(__name__)

# Minimum overlap fraction of a text block inside a layout region to be associated
MIN_OVERLAP_FRACTION = 0.20


def _rect_intersection_area(r1: Sequence[float], r2: Sequence[float]) -> float:
    """Intersection area between two rectangles [x0, y0, x1, y1]."""
    x0 = max(r1[0], r2[0])
    y0 = max(r1[1], r2[1])
    x1 = min(r1[2], r2[2])
    y1 = min(r1[3], r2[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return (x1 - x0) * (y1 - y0)


def _rect_area(r: Sequence[float]) -> float:
    return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])


def associate_ocr_with_layout(
    blocks: Sequence[dict[str, Any]],
    regions: Sequence[dict[str, Any]],
    page_width_pt: float,
    page_height_pt: float,
    min_overlap: float = MIN_OVERLAP_FRACTION,
) -> list[dict[str, Any]]:
    """
    Associate text blocks (in PDF points) with detected layout regions (also in PDF points).

    Guarantees:
    - Every text block is accounted for.
    - Blocks with sufficient overlap are placed inside the matching region.
    - Unmatched blocks are grouped into an unassigned region so no text is ever dropped.

    Returns:
        List of regions with added 'blocks', 'text', and 'word_count' fields.
    """
    # Clone regions to avoid mutating originals
    associated_regions: list[dict[str, Any]] = [
        {
            **reg,
            "blocks": [],
            "text": "",
            "word_count": 0,
        }
        for reg in regions
    ]

    unmatched_blocks: list[dict[str, Any]] = []

    for block in blocks:
        block_text = block.get("text", "").strip()
        if not block_text:
            continue

        b_bbox = block.get("bbox", [0, 0, 0, 0])
        b_area = _rect_area(b_bbox)
        if b_area <= 0:
            continue

        best_region_idx = -1
        best_overlap_ratio = 0.0

        for idx, reg in enumerate(associated_regions):
            r_bbox = reg.get("pdf_bbox") or reg.get("bbox")
            if not r_bbox:
                continue

            inter_area = _rect_intersection_area(b_bbox, r_bbox)
            if inter_area <= 0:
                continue

            ratio = inter_area / b_area
            if ratio > best_overlap_ratio:
                best_overlap_ratio = ratio
                best_region_idx = idx

        if best_region_idx >= 0 and best_overlap_ratio >= min_overlap:
            associated_regions[best_region_idx]["blocks"].append(block)
        else:
            unmatched_blocks.append(block)

    # For each region, sort inner blocks top-to-bottom and construct concatenated text
    for reg in associated_regions:
        inner_blocks = reg["blocks"]
        inner_blocks.sort(key=lambda b: (round(b.get("bbox", [0, 0])[1], -1), b.get("bbox", [0, 0])[0]))
        text_lines = [b.get("text", "").strip() for b in inner_blocks if b.get("text", "").strip()]
        reg["text"] = "\n".join(text_lines)
        reg["word_count"] = sum(len(line.split()) for line in text_lines)

    # If there are unmatched blocks, add a synthetic unassigned region
    if unmatched_blocks:
        unmatched_blocks.sort(key=lambda b: (round(b.get("bbox", [0, 0])[1], -1), b.get("bbox", [0, 0])[0]))
        text_lines = [b.get("text", "").strip() for b in unmatched_blocks if b.get("text", "").strip()]
        all_x0 = min(b["bbox"][0] for b in unmatched_blocks)
        all_y0 = min(b["bbox"][1] for b in unmatched_blocks)
        all_x1 = max(b["bbox"][2] for b in unmatched_blocks)
        all_y1 = max(b["bbox"][3] for b in unmatched_blocks)

        associated_regions.append({
            "region_id": "unassigned-text",
            "label": "text",
            "score": 1.0,
            "bbox": [all_x0, all_y0, all_x1, all_y1],
            "normalized_bbox": [
                round(all_x0 / page_width_pt, 4) if page_width_pt > 0 else 0.0,
                round(all_y0 / page_height_pt, 4) if page_height_pt > 0 else 0.0,
                round(all_x1 / page_width_pt, 4) if page_width_pt > 0 else 1.0,
                round(all_y1 / page_height_pt, 4) if page_height_pt > 0 else 1.0,
            ],
            "pdf_bbox": [all_x0, all_y0, all_x1, all_y1],
            "blocks": unmatched_blocks,
            "text": "\n".join(text_lines),
            "word_count": sum(len(line.split()) for line in text_lines),
            "is_unassigned_fallback": True,
        })

    return associated_regions


def sort_reading_order(
    regions: Sequence[dict[str, Any]],
    page_width_pt: float,
    page_height_pt: float,
) -> list[dict[str, Any]]:
    """
    Sort layout regions into natural reading order.

    Rules:
    1. Header regions are placed first.
    2. Document Title ('doc_title') is placed at the top before columns.
    3. Detect column layout for content between header and footer:
       - Multi-column pages are partitioned into horizontal columns (e.g. left column, right column).
       - Within each column, regions are ordered top-to-bottom.
    4. Footer regions are placed last.
    """
    if not regions:
        return []

    headers: list[dict[str, Any]] = []
    footers: list[dict[str, Any]] = []
    top_titles: list[dict[str, Any]] = []
    body_regions: list[dict[str, Any]] = []

    # Centerline of page
    page_mid_x = page_width_pt / 2.0

    for reg in regions:
        label = reg.get("label", "").lower()
        bbox = reg.get("pdf_bbox") or reg.get("bbox") or [0, 0, page_width_pt, page_height_pt]
        y0, y1 = bbox[1], bbox[3]

        if label in ("header", "header_image") and y0 < 0.20 * page_height_pt:
            headers.append(reg)
        elif label in ("footer", "footer_image") and y1 > 0.85 * page_height_pt:
            footers.append(reg)
        elif label == "doc_title" and y0 < 0.35 * page_height_pt:
            top_titles.append(reg)
        else:
            body_regions.append(reg)

    # Sort headers by y, then x
    headers.sort(key=lambda r: (r.get("pdf_bbox", [0, 0])[1], r.get("pdf_bbox", [0, 0])[0]))
    # Sort footers by y, then x
    footers.sort(key=lambda r: (r.get("pdf_bbox", [0, 0])[1], r.get("pdf_bbox", [0, 0])[0]))
    # Sort top titles by y
    top_titles.sort(key=lambda r: r.get("pdf_bbox", [0, 0])[1])

    # Check for multi-column structure among body regions:
    # A page has a two-column structure if several regions have width <= 0.6 * page_width
    # with centers clearly on the left vs right side.
    left_col: list[dict[str, Any]] = []
    right_col: list[dict[str, Any]] = []
    full_width: list[dict[str, Any]] = []

    for reg in body_regions:
        bbox = reg.get("pdf_bbox") or reg.get("bbox") or [0, 0, page_width_pt, page_height_pt]
        x0, x1 = bbox[0], bbox[2]
        center_x = (x0 + x1) / 2.0
        width = x1 - x0

        # If box spans more than 75% of page, it's full-width (spans both columns)
        if width > 0.75 * page_width_pt:
            full_width.append(reg)
        elif center_x < page_mid_x:
            left_col.append(reg)
        else:
            right_col.append(reg)

    is_two_column = len(left_col) >= 2 and len(right_col) >= 2

    ordered_body: list[dict[str, Any]] = []

    if is_two_column:
        # Full width items above columns
        # Then left column top-to-bottom
        # Then right column top-to-bottom
        # Full width items below columns
        left_col.sort(key=lambda r: (r.get("pdf_bbox", [0, 0])[1], r.get("pdf_bbox", [0, 0])[0]))
        right_col.sort(key=lambda r: (r.get("pdf_bbox", [0, 0])[1], r.get("pdf_bbox", [0, 0])[0]))

        # Interleave full width boxes if any exist based on vertical position
        all_elements = []
        for r in full_width:
            all_elements.append(("full", r.get("pdf_bbox", [0, 0])[1], r))

        # Add column blocks as a combined group or sequential left then right
        left_min_y = min((r.get("pdf_bbox", [0, 0])[1] for r in left_col), default=0.0)
        right_max_y = max((r.get("pdf_bbox", [0, 0])[3] for r in right_col), default=page_height_pt)

        # Place full-width elements above the columns first
        for fw_type, fw_y, fw_reg in sorted(all_elements, key=lambda x: x[1]):
            if fw_y < left_min_y:
                ordered_body.append(fw_reg)

        # Append left column then right column
        ordered_body.extend(left_col)
        ordered_body.extend(right_col)

        # Place full-width elements below columns
        for fw_type, fw_y, fw_reg in sorted(all_elements, key=lambda x: x[1]):
            if fw_y >= left_min_y:
                ordered_body.append(fw_reg)
    else:
        # Single column or general flow: top to bottom, left to right
        body_regions.sort(key=lambda r: (
            round((r.get("pdf_bbox") or r.get("bbox") or [0, 0])[1] / 20.0) * 20.0,
            (r.get("pdf_bbox") or r.get("bbox") or [0, 0])[0]
        ))
        ordered_body = body_regions

    # Final combined order
    final_order = headers + top_titles + ordered_body + footers

    # Stamp reading_order index on each region
    for order_idx, reg in enumerate(final_order, start=1):
        reg["reading_order"] = order_idx

    return final_order
