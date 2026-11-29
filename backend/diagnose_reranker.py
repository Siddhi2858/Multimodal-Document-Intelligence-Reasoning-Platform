import json
from retrieval.hybrid import hybrid_search
from retrieval.reranker import rerank, get_reranker

test_set = json.load(open('evaluation/questions_paraphrase.json', encoding='utf-8'))
questions = {q['id']: q for q in test_set['questions']}

sample_ids = ['f01_p1', 'f02', 't01']

for qid in sample_ids:
    q = questions[qid]
    query = q['question']
    gold = q.get('gold_pages')
    print(f"\n=======================================================")
    print(f"QUESTION ID: {qid} | Gold: {gold}")
    print(f"Query text: {query}")
    print(f"=======================================================")

    # 1. Before rerank (from hybrid_search)
    fused_20 = hybrid_search(query, document_id='eval-paper', top_k=20)
    print("\n--- BEFORE RERANK (top 6 of 20 from hybrid_search) ---")
    for i, c in enumerate(fused_20[:6], 1):
        print(f"  {i}. page {c['page_number']} | rrf_score={c.get('rrf_score')} | dense_score={c.get('score')}")
        print(f"     text: {c['text'][:120]}...")

    # 2. Score with cross-encoder
    model = get_reranker()
    pairs = [(query, c.get("text", "")) for c in fused_20]
    raw_scores = model.predict(pairs)

    print("\n--- CROSS-ENCODER RAW PREDICTIONS ---")
    for i, (c, score) in enumerate(zip(fused_20[:6], raw_scores[:6]), 1):
        print(f"  candidate {i} (page {c['page_number']}): raw_score = {score} (type={type(score)})")
        print(f"     pair[0] (query): {pairs[i-1][0]}")
        print(f"     pair[1] (chunk text snippet): {pairs[i-1][1][:100]}...")

    # 3. After rerank
    reranked = rerank(query, fused_20, top_k=20)
    print("\n--- AFTER RERANK (top 6 of 20) ---")
    for i, c in enumerate(reranked[:6], 1):
        print(f"  {i}. page {c['page_number']} | rerank_score={c.get('rerank_score')} | dense_score={c.get('score')}")
        print(f"     text: {c['text'][:120]}...")
