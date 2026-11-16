"""
Test script for LayoutDetector module
"""
import sys
from pathlib import Path

# Add backend directory to path
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

import pymupdf
from layout.detector import get_layout_detector

pdf_path = Path(r"C:\DL CP\backend\Multimodal-Document-Intelligence-Reasoning-Platform\backend\storage\uploads\Research_Paper.pdf")
if not pdf_path.exists():
    print(f"Error: {pdf_path} not found")
    sys.exit(1)

doc = pymupdf.open(pdf_path)
page = doc[0] # Page 1
pix = page.get_pixmap(dpi=150)
img_bytes = pix.tobytes("png")

from PIL import Image
import io
img = Image.open(io.BytesIO(img_bytes))

detector = get_layout_detector()
print("Initialized detector:", detector)

result = detector.detect_page(
    image=img,
    page_number=1,
    document_id="test-research-paper",
    pdf_page_width=page.rect.width,
    pdf_page_height=page.rect.height,
    save_annotated=True,
)

print(f"Page 1 Detection Results:")
print(f"  Regions detected: {result['region_count']}")
print(f"  Detection time: {result['detection_seconds']}s")
print(f"  Annotated image: {result['annotated_image_path']}")
for i, reg in enumerate(result["regions"]):
    print(f"  [{i+1}] {reg['region_id']} | {reg['label']} (conf: {reg['score']}) | pdf_bbox: {reg['pdf_bbox']}")

assert result["region_count"] > 0, "Expected regions to be detected"
assert result["annotated_image_path"] and Path(result["annotated_image_path"]).exists(), "Annotated image should exist"
print("\nLAYOUT DETECTOR TEST PASSED SUCCESSFULLY!")
