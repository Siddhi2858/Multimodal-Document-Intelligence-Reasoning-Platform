"""
End-to-end benchmark test for optimized QA pipeline with full regression suite.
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
from rag.answerer import answer_question, MODEL, MIN_RETRIEVAL_SCORE

print("=" * 80)
print("QA PIPELINE ACCURACY, RETRIEVAL & REGRESSION VERIFICATION")
print(f"Model: {MODEL} | Retrieval Threshold: {MIN_RETRIEVAL_SCORE} | Top-K: 8")
print("=" * 80)

target_doc_id = "upload-research-paper"
doc = find_document(target_doc_id)
if not doc:
    print(f"Error: {target_doc_id} not found.")
    sys.exit(1)

print(f"Testing on Document: '{target_doc_id}' ({doc.title}, {doc.page_count} pages)")
print(f"Indexed Chunks: {count_chunks(target_doc_id)}")

# Warm up embedder
t0 = time.perf_counter()
embed_query("warmup")
print(f"SentenceTransformer warmup: {(time.perf_counter() - t0) * 1000:.1f}ms")

target_questions = [
    "What is the accuracy of the Random Forest classifier?",
    "Which seven features were used?",
    "What methodology was used in the research?",
    "What dataset was used?",
    "What is the purpose of the proposed system?",
    "Which technologies were used to implement the system?",
    "What happens when a school receives a low quality score?",
    "What are the limitations of the proposed system?",
]

unrelated_questions = [
    "How do you make strawberry ice cream?",
    "What is the capital of France?",
    "Who won the 1994 FIFA World Cup?",
]

print("\n" + "=" * 80)
print("PART 1: 8 TARGET DOCUMENT QUESTIONS")
print("=" * 80)

results = []

for idx, q in enumerate(target_questions, 1):
    t_start = time.perf_counter()

    t0 = time.perf_counter()
    q_vec = embed_query(q)
    t_embed = (time.perf_counter() - t0) * 1000

    t0 = time.perf_counter()
    chunks = search(q_vec, document_id=target_doc_id, top_k=8)
    t_search = (time.perf_counter() - t0) * 1000

    t0 = time.perf_counter()
    ans = answer_question(q, chunks)
    t_llm = (time.perf_counter() - t0) * 1000

    t_total = (time.perf_counter() - t_start) * 1000
    max_score = chunks[0]["score"] if chunks else 0.0

    print(f"\n[Q{idx}] {q}")
    print(f"  Retrieval: max_score={max_score:.4f} ({len(chunks)} chunks, pages: {[c['page_number'] for c in chunks]})")
    print(f"  Timings: Embed={t_embed:.1f}ms | Search={t_search:.1f}ms | LLM={t_llm:.1f}ms | Total={t_total:.1f}ms ({t_total/1000:.2f}s)")
    print(f"  Found: {ans['found']}")
    if ans["found"]:
        ans_preview = ans['answer'].replace('\n', ' ')
        print(f"  Answer: {ans_preview[:220]}...")
        cited = sorted({s['page_number'] for s in ans['sources']})
        print(f"  Cited Pages: {cited}")
    else:
        print("  Answer: [NOT_FOUND returned - grounded rejection]")

    results.append({
        "question": q,
        "max_score": max_score,
        "t_embed": t_embed,
        "t_search": t_search,
        "t_llm": t_llm,
        "t_total": t_total,
        "found": ans["found"],
    })

print("\n" + "=" * 80)
print("PART 2: OUT-OF-DOCUMENT QUESTIONS (Hallucination Prevention)")
print("=" * 80)

unrelated_results = []
for idx, q in enumerate(unrelated_questions, 1):
    t_start = time.perf_counter()
    q_vec = embed_query(q)
    chunks = search(q_vec, document_id=target_doc_id, top_k=8)
    ans = answer_question(q, chunks)
    t_total = (time.perf_counter() - t_start) * 1000
    max_score = chunks[0]["score"] if chunks else 0.0

    print(f"\n[U{idx}] {q}")
    print(f"  Max retrieval score: {max_score:.4f} (Threshold: {MIN_RETRIEVAL_SCORE})")
    print(f"  Found: {ans['found']} | Total time: {t_total:.1f}ms")
    print(f"  Answer: {ans['answer']!r}")
    assert ans["found"] is False, f"Expected found=False for out-of-domain question '{q}'"
    unrelated_results.append((q, max_score, t_total))

print("\nAll unrelated questions correctly rejected with found=False!")

print("\n" + "=" * 80)
print("SUMMARY TABLE: TARGET QUESTIONS")
print("=" * 80)
print(f"{'#':<3} | {'Question':<45} | {'Score':>6} | {'Found':>5} | {'Total Time':>10}")
print("-" * 80)
for idx, r in enumerate(results, 1):
    q_short = r["question"][:42] + "..." if len(r["question"]) > 45 else r["question"]
    print(f"Q{idx:<2} | {q_short:<45} | {r['max_score']:6.4f} | {str(r['found']):>5} | {r['t_total']:8.1f}ms")

avg_total = sum(r["t_total"] for r in results) / len(results)
print("-" * 80)
print(f"Average Total Latency: {avg_total:.1f}ms ({avg_total/1000:.2f}s)")
