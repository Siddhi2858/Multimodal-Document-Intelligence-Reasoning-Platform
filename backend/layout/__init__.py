"""
backend/layout
--------------
Intelligent Document Layout Detection and Classification package.
Provides PP-DocLayout-L layout detection, page category derivation,
OCR-region association, reading order resolution, and region-aware chunking.
"""

from layout.config import get_layout_config
from layout.detector import LayoutDetector, get_layout_detector
from layout.classifier import PageClassifier, derive_page_classification
from layout.ocr_association import associate_ocr_with_layout, sort_reading_order
from layout.chunker import chunk_document_layout_aware

__all__ = [
    "get_layout_config",
    "LayoutDetector",
    "get_layout_detector",
    "PageClassifier",
    "derive_page_classification",
    "associate_ocr_with_layout",
    "sort_reading_order",
    "chunk_document_layout_aware",
]
