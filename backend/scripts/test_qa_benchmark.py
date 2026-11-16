"""
End-to-end benchmark test for optimized QA pipeline.
"""
import os
import sys
import time
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from dotenv import load_dotenv
load_dotenv(backend_dir / ".env")

from data.catalogue import find_document, get_all_documents
from retrieval.embedder import embed_query
from retrieval.vector_store import count_chunks, search
from rag.answerer import answer_question, MODEL

print("=" * 70)
print("QA PIPELINE BENCHMARK & CITATION VERIFICATION")
print("=" * 70)

# Check documents in catalogue
docs = get_all_documents()
print(f"Total documents in catalogue: {len(docs)}")
ready_docs = [d for d in docs if d.processing_status == "ready"]
print(f"Ready documents: {[d.document_id for d in ready_docs]}")

target_doc_id = "upload-research-paper"
doc = find_document(target_doc_id)
if not doc:
    print(f"WARNING: '{target_doc_id}' not found, using first ready doc: {ready_docs[0].document_id}")
    target_doc_id = ready_docs[0].document_id
    doc = ready_docs[0]

print(f"\nBenchmarking on document: '{target_doc_id}' ({doc.title}, {doc.page_count} pages)")
chunks_count = count_chunks(target_doc_id)
print(f"Total indexed chunks in Qdrant: {chunks_count}")

# Warm up embedder model
t0 = time.perf_counter()
embed_query("warmup")
t_warm = (time.perf_counter() - t0) * 1000
print(f"Embedder warmup time: {t_warm:.1f}ms (SentenceTransformer is now in memory)")

test_questions = [
    "What is the accuracy of the Random Forest classifier?",
    "Which features were used by the model?",
    "What is the purpose of the proposed system?",
    "What methodology was used in the research?",
]

print("\n" + "=" * 70)
print(f"RUNNING LIVE QA BENCHMARK (Model: {MODEL})")
print("=" * 70)

results = []

for idx, q in enumerate(test_questions, 1):
    print(f"\n[Test {idx}] Question: {q}")
    t_start = time.perf_counter()

    # Stage 1: Embedding
    t0 = time.perf_counter()
    q_vec = embed_query(q)
    t_embed = (time.perf_counter() - t0) * 1000

    # Stage 2: Qdrant retrieval
    t0 = time.perf_counter()
    chunks = search(q_vec, document_id=target_doc_id, top_k=5)
    t_search = (time.perf_counter() - t0) * 1000

    # Stage 3: LLM generation
    t0 = time.perf_counter()
    ans = answer_question(q, chunks)
    t_llm = (time.perf_counter() - t0) * 1000

    t_total = (time.perf_counter() - t_start) * 1000

    print(f"  Stage Timings:")
    print(f"    - Embedding:        {t_embed:6.2f} ms")
    print(f"    - Qdrant Search:    {t_search:6.2f} ms ({len(chunks)} chunks, best score: {chunks[0]['score'] if chunks else 0})")
    print(f"    - Gemini LLM:       {t_llm:6.2f} ms")
    print(f"    - Total Stage Time: {t_total:6.2f} ms  ({t_total/1000:.2f}s)")
    print(f"  Result:")
    print(f"    - Found: {ans['found']}")
    print(f"    - Answer: {ans['answer'][:200]}..." if len(ans['answer']) > 200 else f"    - Answer: {ans['answer']}")
    cited_pages = sorted({c['page_number'] for c in ans['sources']})
    print(f"    - Source Pages: {cited_pages}")

    results.append({
        "question": q,
        "t_embed": t_embed,
        "t_search": t_search,
        "t_llm": t_llm,
        "t_total": t_total,
        "found": ans["found"],
        "answer": ans["answer"],
        "sources": cited_pages,
    })

print("\n" + "=" * 70)
print("BENCHMARK SUMMARY TABLE")
print("=" * 70)
print(f"{'Question':<45} | {'Embed':>7} | {'Qdrant':>7} | {'Gemini':>8} | {'Total':>8}")
print("-" * 85)
for r in results:
    q_short = r["question"][:42] + "..." if len(r["question"]) > 45 else r["question"]
    print(f"{q_short:<45} | {r['t_embed']:6.1f}ms | {r['t_search']:6.1f}ms | {r['t_llm']:7.1f}ms | {r['t_total']:7.1f}ms")

avg_embed = sum(r["t_embed"] for r in results) / len(results)
avg_search = sum(r["t_search"] for r in results) / len(results)
avg_llm = sum(r["t_llm"] for r in results) / len(results)
avg_total = sum(r["t_total"] for r in results) / len(results)

print("-" * 85)
print(f"{'AVERAGE':<45} | {avg_embed:6.1f}ms | {avg_search:6.1f}ms | {avg_llm:7.1f}ms | {avg_total:7.1f}ms")
print(f"Average Total Latency: {avg_total/1000:.2f} seconds (Down from ~195-300 seconds!)")

# Test Not Found handling
print("\n" + "=" * 70)
print("TEST: Out-of-domain question (NOT_FOUND verification)")
print("=" * 70)
unrelated_q = "What is the recipe for a chocolate cheesecake with strawberries?"
q_vec = embed_query(unrelated_q)
chunks = search(q_vec, document_id=target_doc_id, top_k=5)
ans_nf = answer_question(unrelated_q, chunks)
print(f"Question: {unrelated_q}")
print(f"Found: {ans_nf['found']}")
print(f"Answer: {ans_nf['answer']!r}")
assert ans_nf["found"] is False, "Expected found=False for out-of-domain question"
print("PASS: System correctly returned found=False when sources do not contain answer.")
