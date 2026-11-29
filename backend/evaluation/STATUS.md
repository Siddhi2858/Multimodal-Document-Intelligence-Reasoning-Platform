## Part A - Step 5 (Answer Stage)
- Removed MIN_RETRIEVAL_SCORE hard gate; rewrote SYSTEM_PROMPT (STRICT_PROMPT env toggle); TOP_K/CONTEXT_CHUNKS=8 (+~290 context tokens/question).
- Files: rag/answerer.py, routers/questions.py, evaluation/run_baseline.py.
- Paper test set (25 q): Correct: 71.4% -> 76.2%, NOT_FOUND on answerable: 5 -> 2, Wrong on unanswerable: 0.0% (0/4), Citation precision: 63.3% -> 75.0%.

## Part B - Step 4 (Context-Enriched Chunks)
- Built index_text (doc title + section headings + figure captions) used strictly for BGE embedding and BM25; payload "text" keeps original chunk.
- Files: ingestion/chunker.py, ingestion/pipeline.py, retrieval/hybrid.py (backed up storage to storage/backup_step4_pre).
- Paraphrase retrieval: Consistency: 76.2% -> 81.0%, Vague Hit@1: 42.9% -> 52.4%, Table Hit@1: 55.0% -> 60.0% (Paper Table Hit@1: 80.0%, Correct: 80.0%).
- Paper test set answers: Correct: 76.2% (16/21), NOT_FOUND on answerable: 2, Wrong on unanswerable: 0.0% (0/4).


## Part 1 - Source Highlighting
- chunker.py: bboxes stored per chunk (merge_bboxes, chunk_page_with_bboxes); figure chunks get fig bbox.
- routers/documents.py: GET /documents/{id}/pages/{n}/image (PyMuPDF 2× PNG, cached to storage/page_images/).
- frontend: WorkspacePage "Page Image" tab with bbox overlay; qa.ts bboxes field; backup at storage/backup_part1.
- Re-ingest eval-paper: hit@1=66.7%, hit@5=95.2%, context=81.0%. Bbox check: chunks have bboxes ✓. Build: ✓

## Part 2 - Executive Briefing
- rag/briefing.py: lazy generation with file cache at storage/briefings/{id}.json using Gemini.
- routers/documents.py: GET /documents/{id}/briefing with optional ?refresh=1 parameter.
- frontend: Executive Briefing tab with 4 TL;DR cards, metric pills, mermaid flowchart, suggested inquiry chips.
- Tested: 1 Gemini call on eval-paper -> valid JSON, 4 TL;DR fields, 5 metrics, mermaid flowchart. Build: ✓

## Part 3 - Compare Documents
- routers/compare.py: POST /api/compare with 2-3 document_ids + query, hybrid retrieval per document, single Gemini call.
- main.py: registered compare router under /api.
- frontend: LibraryPage with multi-select checkboxes, "Compare Selected", markdown table + GFM styling, collapsible sources.
- Tested: Python execution on eval-paper and upload-research-paper -> generated markdown comparison table + summary. Build: ✓

## Part 4 - Source Highlighting UI & Citation Fix
- Task 1: Verified bboxes for eval-paper toilet question; non-empty coords within 612x792 pt; previewed & deleted debug image.
- Task 2: Added FullScreenPageModal with 50-300% zoom, keyboard/wheel controls, pan drag, page switch, and source chips.
- Task 3: Added GET /pages/{n}/layout (no model needed, from parsed JSON) & Annotated tab with Text/Figure/Citation toggles.
- Task 4: SYSTEM_PROMPT updated to strictly cite document page numbers; Q1 -> [page 5], Q2 -> [page 4]. Build: ✓
