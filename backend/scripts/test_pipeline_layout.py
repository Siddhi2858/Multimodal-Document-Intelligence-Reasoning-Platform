"""
Test script for Layout Detection + Classification + OCR Association + Reading Order
"""
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

import pymupdf
from ingestion.pdf_parser import parse_pdf
from layout.detector import get_layout_detector
from layout.classifier import derive_page_classification
from layout.ocr_association import associate_ocr_with_layout, sort_reading_order

pdf_path = backend_dir / "storage" / "uploads" / "Research_Paper.pdf"
doc_id = "test-research-paper"

print(f"Parsing PDF: {pdf_path.name}")
pages = parse_pdf(pdf_path, ocr=True)
p1 = pages[0]

print(f"Page 1 parsed: {len(p1['blocks'])} text blocks, {p1['width']}x{p1['height']} pt")

# Render page 1
doc = pymupdf.open(pdf_path)
page = doc[0]
pix = page.get_pixmap(dpi=150)
from PIL import Image
import io
img = Image.open(io.BytesIO(pix.tobytes("png")))

detector = get_layout_detector()
layout_res = detector.detect_page(
    image=img,
    page_number=1,
    document_id=doc_id,
    pdf_page_width=p1["width"],
    pdf_page_height=p1["height"],
    save_annotated=True,
)

print(f"Detected {layout_res['region_count']} regions.")

# Classify page
classification = derive_page_classification(
    regions=layout_res["regions"],
    page_width=p1["width"],
    page_height=p1["height"],
    native_char_count=p1["char_count"],
    has_figures=bool(p1.get("figures")),
)

print("Page Classification:")
print(f"  page_type: {classification['page_type']}")
print(f"  verbose: {classification['page_type_verbose']}")
print(f"  probabilities: {classification['probabilities']}")
print(f"  area shares: {classification['area_shares']}")
print(f"  confidence: {classification['confidence']}")

# Associate OCR blocks
associated_regions = associate_ocr_with_layout(
    blocks=p1["blocks"],
    regions=layout_res["regions"],
    page_width_pt=p1["width"],
    page_height_pt=p1["height"],
)

# Sort reading order
ordered_regions = sort_reading_order(
    regions=associated_regions,
    page_width_pt=p1["width"],
    page_height_pt=p1["height"],
)

print(f"\nOrdered Regions (count={len(ordered_regions)}):")
for reg in ordered_regions:
    word_count = reg.get("word_count", 0)
    preview = reg.get("text", "").replace("\n", " ")[:60]
    print(f"  Order #{reg['reading_order']} | {reg['label']} ({reg['region_id']}): {word_count} words | {preview}...")

print("\nPIPELINE LAYOUT & READING ORDER TEST PASSED!")
