"""
layout/detector.py
------------------
PP-DocLayout-L Document Layout Detection Module.
Loads the pretrained PaddleOCR PP-DocLayout-L model once and performs
fast, robust inference over rendered PDF page images.
"""

import logging
import os
import time
from pathlib import Path
from typing import Any, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from layout.config import LayoutConfig, get_layout_config

logger = logging.getLogger(__name__)

# Category color map for visualization (Folio palette)
REGION_COLORS = {
    "doc_title": "#8b5cf6",        # Purple
    "paragraph_title": "#a855f7",  # Light Purple
    "text": "#3b82f6",             # Blue
    "abstract": "#60a5fa",         # Light Blue
    "content": "#2563eb",          # Darker Blue
    "table": "#10b981",            # Emerald Green
    "table_title": "#059669",      # Dark Green
    "image": "#f59e0b",            # Amber
    "figure_title": "#d97706",     # Dark Amber
    "chart": "#f97316",            # Orange
    "chart_title": "#ea580c",      # Dark Orange
    "header": "#64748b",           # Slate Gray
    "footer": "#94a3b8",           # Light Slate
    "header_image": "#475569",     # Slate
    "footer_image": "#475569",     # Slate
    "formula": "#ec4899",          # Pink
    "formula_number": "#f43f5e",   # Rose
    "algorithm": "#06b6d4",        # Cyan
    "reference": "#6b7280",        # Gray
    "footnote": "#71717a",         # Zinc
    "seal": "#e11d48",             # Crimson
    "number": "#9ca3af",           # Gray
    "aside_text": "#64748b",       # Slate
    "default": "#6b7280",
}


def _safe_float(val: Any) -> float:
    return float(val) if val is not None else 0.0


def _safe_int(val: Any) -> int:
    return int(val) if val is not None else 0


class LayoutDetector:
    """Wrapper around PaddleOCR PP-DocLayout-L for document layout analysis."""

    def __init__(self, config: LayoutConfig | None = None) -> None:
        self.config = config or get_layout_config()
        self._model = None
        self._initialized = False

    def initialize(self) -> None:
        """Initialize the PP-DocLayout-L model safely."""
        if self._initialized:
            return

        # Ensure Paddle environment variables are set before import
        os.environ["PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT"] = "False"
        os.environ["FLAGS_use_mkldnn"] = "0"
        os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"

        # Explicitly import torch first to avoid Windows C-runtime/shm.dll procedure lookup collision
        try:
            import torch  # noqa: F401
        except ImportError:
            pass

        try:
            from paddleocr import LayoutDetection

            kwargs: dict[str, Any] = {
                "model_name": self.config.model_name,
                "device": self.config.device,
                "enable_mkldnn": False,
            }
            if self.config.model_dir:
                kwargs["model_dir"] = self.config.model_dir

            logger.info("Initializing PP-DocLayout-L detector (device=%s)...", self.config.device)
            started = time.perf_counter()
            self._model = LayoutDetection(**kwargs)
            self._initialized = True
            logger.info("PP-DocLayout-L initialized in %.2fs", time.perf_counter() - started)
        except Exception as exc:
            logger.exception("Failed to initialize PP-DocLayout-L model: %s", exc)
            self._initialized = False
            self._model = None
            raise RuntimeError(f"Could not initialize PP-DocLayout-L detector: {exc}") from exc

    def is_available(self) -> bool:
        """Check if the model is ready for inference."""
        return self._initialized and self._model is not None

    def detect_page(
        self,
        image: Image.Image | np.ndarray | str | Path,
        page_number: int = 1,
        document_id: str = "",
        pdf_page_width: float | None = None,
        pdf_page_height: float | None = None,
        save_annotated: bool | None = None,
    ) -> dict[str, Any]:
        """
        Detect layout regions on a single page image.

        Args:
            image: PIL Image, numpy array, or path to an image file.
            page_number: 1-indexed page number.
            document_id: Identifier of the document.
            pdf_page_width: Original PDF page width in points (for coordinate transformation).
            pdf_page_height: Original PDF page height in points.
            save_annotated: Whether to generate and save an annotated image.

        Returns:
            Dictionary with page layout detection results.
        """
        if not self.is_available():
            self.initialize()

        if save_annotated is None:
            save_annotated = self.config.save_annotated

        # Prepare PIL Image and dimensions
        pil_image: Image.Image
        temp_file_to_clean: Path | None = None

        if isinstance(image, (str, Path)):
            img_path = Path(image)
            if not img_path.exists():
                raise FileNotFoundError(f"Page image not found: {img_path}")
            pil_image = Image.open(img_path).convert("RGB")
            input_target = str(img_path)
        elif isinstance(image, np.ndarray):
            pil_image = Image.fromarray(image).convert("RGB")
            # Save temporarily if needed by predictor
            temp_file_to_clean = self.config.layouts_dir / f"tmp_{document_id}_p{page_number}_{os.getpid()}.png"
            pil_image.save(temp_file_to_clean)
            input_target = str(temp_file_to_clean)
        elif isinstance(image, Image.Image):
            pil_image = image.convert("RGB")
            temp_file_to_clean = self.config.layouts_dir / f"tmp_{document_id}_p{page_number}_{os.getpid()}.png"
            pil_image.save(temp_file_to_clean)
            input_target = str(temp_file_to_clean)
        else:
            raise TypeError(f"Unsupported image input type: {type(image)}")

        img_width, img_height = pil_image.size
        # Coordinate scaling to PDF points if PDF dimensions provided
        scale_x = (pdf_page_width / img_width) if pdf_page_width and img_width > 0 else 1.0
        scale_y = (pdf_page_height / img_height) if pdf_page_height and img_height > 0 else 1.0

        regions: list[dict[str, Any]] = []
        started = time.perf_counter()

        try:
            outputs = self._model.predict(input_target)
        except Exception as exc:
            logger.exception("PP-DocLayout-L inference failed on page %d of %s: %s", page_number, document_id, exc)
            return {
                "document_id": document_id,
                "page_number": page_number,
                "image_width": img_width,
                "image_height": img_height,
                "pdf_page_width": pdf_page_width or round(img_width * (72.0 / self.config.dpi), 1),
                "pdf_page_height": pdf_page_height or round(img_height * (72.0 / self.config.dpi), 1),
                "regions": [],
                "region_count": 0,
                "error": str(exc),
                "detection_seconds": round(time.perf_counter() - started, 3),
                "annotated_image_path": None,
            }
        finally:
            if temp_file_to_clean and temp_file_to_clean.exists():
                try:
                    temp_file_to_clean.unlink()
                except OSError:
                    pass

        # Extract predictions
        region_counter = 1
        for item in outputs:
            boxes = item.get("boxes", []) if isinstance(item, dict) else getattr(item, "boxes", [])
            for box in boxes:
                score = _safe_float(box.get("score") if isinstance(box, dict) else getattr(box, "score", 0.0))
                if score < self.config.confidence_threshold:
                    continue

                label = str(box.get("label") if isinstance(box, dict) else getattr(box, "label", "text"))
                coords = box.get("coordinate") if isinstance(box, dict) else getattr(box, "coordinate", [0, 0, 0, 0])
                x0, y0, x1, y1 = [_safe_float(c) for c in coords]

                # Constrain within image boundaries
                x0 = max(0.0, min(float(img_width), x0))
                y0 = max(0.0, min(float(img_height), y0))
                x1 = max(0.0, min(float(img_width), x1))
                y1 = max(0.0, min(float(img_height), y1))

                if x1 <= x0 or y1 <= y0:
                    continue  # degenerate box

                # Normalized coordinates (0.0 to 1.0)
                norm_bbox = [
                    round(x0 / img_width, 4),
                    round(y0 / img_height, 4),
                    round(x1 / img_width, 4),
                    round(y1 / img_height, 4),
                ]

                # PDF point coordinates
                pdf_bbox = [
                    round(x0 * scale_x, 1),
                    round(y0 * scale_y, 1),
                    round(x1 * scale_x, 1),
                    round(y1 * scale_y, 1),
                ]

                region_id = f"{document_id or 'doc'}-p{page_number}-r{region_counter}"
                region_counter += 1

                regions.append({
                    "region_id": region_id,
                    "label": label,
                    "score": round(score, 4),
                    "bbox": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                    "normalized_bbox": norm_bbox,
                    "pdf_bbox": pdf_bbox,
                    "page_number": page_number,
                    "document_id": document_id,
                })

        detection_seconds = round(time.perf_counter() - started, 3)

        # Annotated image generation
        annotated_path_str: str | None = None
        if save_annotated:
            doc_layout_dir = self.config.layouts_dir / (document_id or "default")
            doc_layout_dir.mkdir(parents=True, exist_ok=True)
            annotated_file = doc_layout_dir / f"page_{page_number:04d}_annotated.png"
            self.render_annotated_image(pil_image, regions, save_path=annotated_file)
            annotated_path_str = str(annotated_file)

        return {
            "document_id": document_id,
            "page_number": page_number,
            "image_width": img_width,
            "image_height": img_height,
            "pdf_page_width": pdf_page_width or round(img_width * (72.0 / self.config.dpi), 1),
            "pdf_page_height": pdf_page_height or round(img_height * (72.0 / self.config.dpi), 1),
            "regions": regions,
            "region_count": len(regions),
            "error": None,
            "detection_seconds": detection_seconds,
            "annotated_image_path": annotated_path_str,
        }

    def detect_pages(
        self,
        images_with_metadata: Sequence[tuple[Image.Image | np.ndarray | str | Path, int, float, float]],
        document_id: str,
        save_annotated: bool | None = None,
    ) -> list[dict[str, Any]]:
        """
        Process multiple pages sequentially to maintain controlled memory footprint.

        Args:
            images_with_metadata: List of (image, page_number, pdf_width, pdf_height).
            document_id: Document ID.
            save_annotated: Whether to save visualization images.
        """
        results: list[dict[str, Any]] = []
        for img, page_num, pdf_w, pdf_h in images_with_metadata:
            res = self.detect_page(
                image=img,
                page_number=page_num,
                document_id=document_id,
                pdf_page_width=pdf_w,
                pdf_page_height=pdf_h,
                save_annotated=save_annotated,
            )
            results.append(res)
        return results

    @staticmethod
    def render_annotated_image(
        image: Image.Image,
        regions: list[dict[str, Any]],
        save_path: Path | str | None = None,
    ) -> Image.Image:
        """
        Draw clean bounding boxes with labels and confidence badges on the image.
        Uses a semi-transparent overlay and clear borders.
        """
        base = image.copy().convert("RGBA")
        overlay = Image.new("RGBA", base.size, (255, 255, 255, 0))
        draw_overlay = ImageDraw.Draw(overlay)
        draw_base = ImageDraw.Draw(base)

        font = None
        try:
            # Try loading a system sans-serif font
            font = ImageFont.truetype("arial.ttf", 14)
        except OSError:
            font = ImageFont.load_default()

        for region in regions:
            x0, y0, x1, y1 = region["bbox"]
            label = region["label"]
            score = region["score"]
            color_hex = REGION_COLORS.get(label, REGION_COLORS["default"])

            # Hex to RGB
            h = color_hex.lstrip("#")
            r, g, b = tuple(int(h[i:i+2], 16) for i in (0, 2, 4))

            # Fill with 15% opacity
            draw_overlay.rectangle([x0, y0, x1, y1], fill=(r, g, b, 38))
            # Border with full opacity
            draw_base.rectangle([x0, y0, x1, y1], outline=(r, g, b, 255), width=2)

            # Badge tag
            badge_text = f"{label} {score:.2f}"
            badge_padding = 4
            left, top, right, bottom = draw_base.textbbox((x0, y0 - 18), badge_text, font=font)
            # If tag goes above top of image, place it inside box
            if top < 0:
                top = y0
                bottom = y0 + 16
            draw_base.rectangle([left - badge_padding, top - 2, right + badge_padding, bottom + 2], fill=(r, g, b, 230))
            draw_base.text((left, top), badge_text, fill=(255, 255, 255, 255), font=font)

        combined = Image.alpha_composite(base, overlay).convert("RGB")
        if save_path:
            Path(save_path).parent.mkdir(parents=True, exist_ok=True)
            combined.save(save_path, "PNG")

        return combined


_detector_instance: LayoutDetector | None = None


def get_layout_detector() -> LayoutDetector:
    """Return singleton LayoutDetector instance."""
    global _detector_instance
    if _detector_instance is None:
        _detector_instance = LayoutDetector()
    return _detector_instance
