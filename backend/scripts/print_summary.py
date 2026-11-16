import json
from pathlib import Path

p = Path(__file__).resolve().parent.parent / "storage" / "parsed" / "eval-paper-layout.json"
with open(p, "r", encoding="utf-8") as f:
    data = json.load(f)

print(f"Document ID: {data['document_id']}")
print(f"Filename: {data['filename']}")
print(f"Total Pages: {len(data['pages'])}")
print("-" * 60)
for page in data["pages"]:
    p_num = page["page_number"]
    p_type = page.get("page_type")
    p_verb = page.get("page_type_verbose")
    regions = page.get("layout_regions", [])
    cls_meta = page.get("layout_classification", {})
    cov = cls_meta.get("area_shares", {}).get("page_coverage", 0)
    shares = cls_meta.get("area_shares", {})
    probs = page.get("probabilities", {})
    print(f"Page {p_num:2d}: {p_type:<12} ({p_verb:<13}) | {len(regions):2d} regions | coverage: {cov:.1%} | shares: {shares} | probs: {probs}")
