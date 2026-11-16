"""
layout/classifier.py
--------------------
Explainable Page-Level Classification Derived from PP-DocLayout-L Regions.

Derives one of the four project page-level categories:
    - text_heavy
    - table_heavy  (represented as "table" for frontend compatibility)
    - figure_heavy (represented as "figure" for frontend compatibility)
    - mixed_layout (represented as "mixed" for frontend compatibility)

Uses union-based area coverage to prevent double-counting overlapping boxes.
"""

import logging
from typing import Any, Sequence

from models.page import PageProbabilities
from layout.config import LayoutConfig, get_layout_config

logger = logging.getLogger(__name__)

# Region label taxonomy groupings
LABEL_GROUPS = {
    "text_body": {"text", "content", "abstract"},
    "text_titles": {"doc_title", "paragraph_title"},
    "text_auxiliary": {"aside_text", "footnote", "reference", "algorithm", "number"},
    "table": {"table", "table_title"},
    "figure": {
        "image", "figure_title", "chart", "chart_title",
        "seal", "header_image", "footer_image", "formula", "formula_number"
    },
    "header_footer": {"header", "footer", "header_image", "footer_image"},
}


def _box_area(box: Sequence[float]) -> float:
    x0, y0, x1, y1 = box
    return max(0.0, x1 - x0) * max(0.0, y1 - y0)


def _compute_union_area(boxes: Sequence[Sequence[float]], grid_step: int = 10) -> float:
    """
    Compute non-overlapping union area of a collection of 2D bounding boxes.
    Uses discrete 2D scanline / grid-interval decomposition for fast exact coverage.
    """
    if not boxes:
        return 0.0

    valid_boxes = [b for b in boxes if len(b) >= 4 and b[2] > b[0] and b[3] > b[1]]
    if not valid_boxes:
        return 0.0

    # 1D coordinate compression along X-axis
    x_coords = sorted(set([b[0] for b in valid_boxes] + [b[2] for b in valid_boxes]))
    total_area = 0.0

    for i in range(len(x_coords) - 1):
        x_left = x_coords[i]
        x_right = x_coords[i + 1]
        width = x_right - x_left
        if width <= 0:
            continue

        # Collect active y-intervals covering this x-strip
        y_intervals: list[tuple[float, float]] = []
        for b in valid_boxes:
            if b[0] <= x_left and b[2] >= x_right:
                y_intervals.append((b[1], b[3]))

        if not y_intervals:
            continue

        # Merge overlapping 1D intervals
        y_intervals.sort()
        merged_height = 0.0
        cur_start, cur_end = y_intervals[0]

        for start, end in y_intervals[1:]:
            if start <= cur_end:
                cur_end = max(cur_end, end)
            else:
                merged_height += (cur_end - cur_start)
                cur_start, cur_end = start, end
        merged_height += (cur_end - cur_start)

        total_area += width * merged_height

    return total_area


class PageClassifier:
    """Derives page-level categories from fine-grained region detections."""

    def __init__(self, config: LayoutConfig | None = None) -> None:
        self.config = config or get_layout_config()

    def classify_page_layout(
        self,
        regions: Sequence[dict[str, Any]],
        page_width: float,
        page_height: float,
        native_char_count: int = 0,
        has_figures: bool = False,
    ) -> dict[str, Any]:
        """
        Classify page based on region detections and non-overlapping area shares.

        Returns:
            Dictionary containing:
                page_type: "text_heavy" | "table" | "figure" | "mixed"
                page_type_verbose: "text_heavy" | "table_heavy" | "figure_heavy" | "mixed_layout"
                probabilities: PageProbabilities
                area_shares: dict
                region_counts: dict
                confidence: float
                classification_method: str
        """
        page_area = max(1.0, float(page_width * page_height))

        # Filter by confidence threshold
        active_regions = [
            r for r in regions
            if r.get("score", 1.0) >= self.config.confidence_threshold
        ]

        # Separate bounding boxes by group (using normalized_bbox for resolution independence)
        boxes_by_group: dict[str, list[list[float]]] = {
            "text": [],
            "table": [],
            "figure": [],
            "header_footer": [],
            "titles": [],
        }

        counts_by_group: dict[str, int] = {
            "text": 0,
            "table": 0,
            "figure": 0,
            "header_footer": 0,
            "titles": 0,
            "total": len(active_regions),
        }

        for r in active_regions:
            label = r.get("label", "text").lower()
            # Prefer normalized_bbox [0..1] for scale-independent geometric calculations
            bbox = r.get("normalized_bbox")
            if not bbox or len(bbox) < 4:
                # Fallback to normalizing whatever bbox is present
                raw_bbox = r.get("pdf_bbox") or r.get("bbox") or [0, 0, 0, 0]
                pw = max(1.0, page_width)
                ph = max(1.0, page_height)
                bbox = [raw_bbox[0] / pw, raw_bbox[1] / ph, raw_bbox[2] / pw, raw_bbox[3] / ph]

            if label in LABEL_GROUPS["text_body"] or label in LABEL_GROUPS["text_auxiliary"]:
                boxes_by_group["text"].append(bbox)
                counts_by_group["text"] += 1
            elif label in LABEL_GROUPS["text_titles"]:
                boxes_by_group["titles"].append(bbox)
                boxes_by_group["text"].append(bbox)  # titles also count towards text coverage
                counts_by_group["titles"] += 1
            elif label in LABEL_GROUPS["table"]:
                boxes_by_group["table"].append(bbox)
                counts_by_group["table"] += 1
            elif label in LABEL_GROUPS["figure"]:
                boxes_by_group["figure"].append(bbox)
                counts_by_group["figure"] += 1
            elif label in LABEL_GROUPS["header_footer"]:
                boxes_by_group["header_footer"].append(bbox)
                counts_by_group["header_footer"] += 1
            else:
                boxes_by_group["text"].append(bbox)
                counts_by_group["text"] += 1

        # Calculate union area for each group (in normalized units where total page area = 1.0)
        area_text = _compute_union_area(boxes_by_group["text"])
        area_table = _compute_union_area(boxes_by_group["table"])
        area_figure = _compute_union_area(boxes_by_group["figure"])
        area_header_footer = _compute_union_area(boxes_by_group["header_footer"])

        all_boxes = (
            boxes_by_group["text"]
            + boxes_by_group["table"]
            + boxes_by_group["figure"]
            + boxes_by_group["header_footer"]
        )
        total_content_area = max(0.001, _compute_union_area(all_boxes))

        # Relative share of active content area
        share_text = min(1.0, area_text / total_content_area)
        share_table = min(1.0, area_table / total_content_area)
        share_figure = min(1.0, area_figure / total_content_area)
        share_header_footer = min(1.0, area_header_footer / total_content_area)

        # Share of total page area (page_area in normalized coords is 1.0)
        page_share_text = min(1.0, area_text)
        page_share_table = min(1.0, area_table)
        page_share_figure = min(1.0, area_figure)

        # Handle pages with zero detected regions
        if not active_regions:
            if native_char_count > 300:
                page_type = "text_heavy"
                page_type_verbose = "text_heavy"
                probs = PageProbabilities(text_heavy=0.75, table=0.08, figure=0.07, mixed=0.10)
                conf = 0.70
            elif has_figures:
                page_type = "figure"
                page_type_verbose = "figure_heavy"
                probs = PageProbabilities(text_heavy=0.15, table=0.05, figure=0.70, mixed=0.10)
                conf = 0.65
            else:
                page_type = "mixed"
                page_type_verbose = "mixed_layout"
                probs = PageProbabilities(text_heavy=0.30, table=0.20, figure=0.20, mixed=0.30)
                conf = 0.50

            return {
                "page_type": page_type,
                "page_type_verbose": page_type_verbose,
                "probabilities": probs.model_dump(),
                "area_shares": {
                    "text": 0.0,
                    "table": 0.0,
                    "figure": 0.0,
                    "header_footer": 0.0,
                    "content_coverage": 0.0,
                },
                "region_counts": counts_by_group,
                "confidence": conf,
                "classification_method": "fallback_zero_detections",
                "thresholds_used": {
                    "table_min_area": self.config.table_min_area_share,
                    "figure_min_area": self.config.figure_min_area_share,
                    "text_heavy_min_area": self.config.text_heavy_min_area_share,
                },
            }

        # Classification decision rules
        # Rule 1: Table-heavy page
        is_table_heavy = (
            (share_table >= self.config.table_min_area_share or page_share_table >= 0.12)
            and share_table > share_figure
            and (share_table >= 0.25 or counts_by_group["table"] >= 2)
        )

        # Rule 2: Figure-heavy page
        is_figure_heavy = (
            (share_figure >= self.config.figure_min_area_share or page_share_figure >= 0.12)
            and share_figure > share_table
            and (share_figure >= 0.25 or counts_by_group["figure"] >= 2)
        )

        # Rule 3: Mixed layout (combination of meaningful text + visual/table element, or both tables & figures)
        has_multiple_modalities = (
            (share_table >= 0.08 and share_figure >= 0.08)
            or (share_text >= 0.25 and (share_table >= 0.10 or share_figure >= 0.10))
            or (counts_by_group["table"] >= 1 and counts_by_group["figure"] >= 1)
        )

        if is_table_heavy and not has_multiple_modalities:
            page_type = "table"
            page_type_verbose = "table_heavy"
            prob_table = min(0.92, max(0.65, 0.50 + share_table * 0.45))
            prob_text = (1.0 - prob_table) * 0.40
            prob_fig = (1.0 - prob_table) * 0.30
            prob_mixed = (1.0 - prob_table) * 0.30
        elif is_figure_heavy and not has_multiple_modalities:
            page_type = "figure"
            page_type_verbose = "figure_heavy"
            prob_fig = min(0.92, max(0.65, 0.50 + share_figure * 0.45))
            prob_text = (1.0 - prob_fig) * 0.40
            prob_table = (1.0 - prob_fig) * 0.30
            prob_mixed = (1.0 - prob_fig) * 0.30
        elif has_multiple_modalities:
            page_type = "mixed"
            page_type_verbose = "mixed_layout"
            prob_mixed = min(0.85, max(0.55, 0.35 + (share_table + share_figure) * 0.35))
            rem = 1.0 - prob_mixed
            sum_shares = (share_text + share_table + share_figure) or 1.0
            prob_text = rem * (share_text / sum_shares)
            prob_table = rem * (share_table / sum_shares)
            prob_fig = rem * (share_figure / sum_shares)
        else:
            page_type = "text_heavy"
            page_type_verbose = "text_heavy"
            prob_text = min(0.95, max(0.65, 0.50 + share_text * 0.45))
            prob_table = (1.0 - prob_text) * 0.25
            prob_fig = (1.0 - prob_text) * 0.35
            prob_mixed = (1.0 - prob_text) * 0.40

        probs = PageProbabilities(
            text_heavy=round(prob_text, 3),
            table=round(prob_table, 3),
            figure=round(prob_fig, 3),
            mixed=round(prob_mixed, 3),
        )

        confidence = max(probs.text_heavy, probs.table, probs.figure, probs.mixed)

        return {
            "page_type": page_type,
            "page_type_verbose": page_type_verbose,
            "probabilities": probs.model_dump(),
            "area_shares": {
                "text": round(share_text, 3),
                "table": round(share_table, 3),
                "figure": round(share_figure, 3),
                "header_footer": round(share_header_footer, 3),
                "page_coverage": round(min(1.0, total_content_area), 3),
            },
            "region_counts": counts_by_group,
            "confidence": round(confidence, 3),
            "classification_method": "pp_doclayout_derived",
            "thresholds_used": {
                "table_min_area": self.config.table_min_area_share,
                "figure_min_area": self.config.figure_min_area_share,
                "text_heavy_min_area": self.config.text_heavy_min_area_share,
            },
        }


_classifier_instance: PageClassifier | None = None


def derive_page_classification(
    regions: Sequence[dict[str, Any]],
    page_width: float,
    page_height: float,
    native_char_count: int = 0,
    has_figures: bool = False,
) -> dict[str, Any]:
    """Convenience helper to classify a page from its regions."""
    global _classifier_instance
    if _classifier_instance is None:
        _classifier_instance = PageClassifier()
    return _classifier_instance.classify_page_layout(
        regions=regions,
        page_width=page_width,
        page_height=page_height,
        native_char_count=native_char_count,
        has_figures=has_figures,
    )
