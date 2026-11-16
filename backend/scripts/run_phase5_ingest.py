"""
Run full ingestion with PP-DocLayout-L layout detection enabled
"""
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from ingestion.pipeline import ingest_pdf
from retrieval.vector_store import count_chunks, search
from retrieval.embedder import embed_query
from rag.answerer import answer_question

pdf_path = backend_dir / "storage" / "uploads" / "Research_Paper.pdf"
doc_id = "eval-paper-layout"

print(f"Starting ingestion with layout=True on {pdf_path.name}...")
summary = ingest_pdf(pdf_path, document_id=doc_id, ocr=True, layout=True)

print("\nIngestion Summary:")
for k, v in summary.items():
    print(f"  {k}: {v}")

print(f"\nChecking Qdrant indexed chunks for {doc_id}:")
total = count_chunks(doc_id)
print(f"  Total chunks in Qdrant: {total}")

# Verify chunk layout metadata in Qdrant
query_vec = embed_query("What is E-Manyata Pranali?")
hits = search(query_vec, document_id=doc_id, top_k=3)
print(f"\nTop 3 retrieval hits for 'What is E-Manyata Pranali?':")
for i, h in enumerate(hits, 1):
    print(f"  [{i}] chunk_id={h['chunk_id']} | page={h['page_number']} | score={h['score']:.4f}")
    print(f"      page_type={h.get('page_type')} | region_labels={h.get('region_labels')} | reading_order={h.get('reading_order')}")
    print(f"      text={h['text'][:120]}...\n")

# Verify RAG answer generation
print("Generating RAG answer...")
rag_result = answer_question("What is E-Manyata Pranali?", hits)
print(f"  Answer found: {rag_result['found']}")
print(f"  Answer:\n{rag_result['answer']}")

print("\nPHASE 5 INGESTION & RETRIEVAL VERIFICATION COMPLETE!")
