import sys
from pathlib import Path
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from retrieval.vector_store import search
from retrieval.embedder import embed_query

doc_id = "eval-paper-layout"
query_vec = embed_query("What is E-Manyata Pranali?")
hits = search(query_vec, document_id=doc_id, top_k=3)
print(f"Retrieved {len(hits)} hits:")
for i, h in enumerate(hits, 1):
    print(f"[{i}] chunk_id={h['chunk_id']} | page={h['page_number']} | score={h['score']:.4f}")
    print(f"    page_type={h.get('page_type')} | region_labels={h.get('region_labels')} | reading_order={h.get('reading_order')}")
    print(f"    text snippet={h['text'][:100]}...\n")
