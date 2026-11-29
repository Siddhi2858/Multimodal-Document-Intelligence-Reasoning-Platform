# Folio — Backend API

FastAPI backend for the **Folio Multimodal Document Intelligence and Reasoning Platform**.

---

## Quick Start

### 1. Install dependencies

```bash
cd backend
pip install -r requirements.txt
```

### 2. Run the development server

```bash
uvicorn main:app --reload --port 8000
```

The API will be available at `http://localhost:8000`.

Interactive API docs (Swagger UI) are at `http://localhost:8000/docs`.

---

## Project Structure

```
backend/
├── main.py               ← FastAPI app, CORS, router registration
├── requirements.txt      ← Python dependencies
│
├── models/               ← Pydantic data models (schemas)
│   ├── document.py       ← DocumentRecord
│   ├── page.py           ← PageRecord, PageProbabilities
│   ├── qa.py             ← AskRequest, QuestionResponse, QuestionSource
│   └── history.py        ← HistoryEntry
│
├── data/                 ← In-memory data stores
│   ├── catalogue.py      ← Document list + helpers
│   ├── pages.py          ← Page classification data
│   ├── qa_bank.py        ← Pre-written Q&A pairs + lookup logic
│   └── history.py        ← Query history store
│
└── routers/              ← API route handlers
    ├── documents.py      ← /api/documents/* endpoints
    ├── questions.py      ← /api/documents/{id}/ask endpoint
    └── history.py        ← /api/history endpoint
```

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/` | Health check |
| `GET` | `/api/documents` | List all documents |
| `GET` | `/api/documents/{id}` | Get one document |
| `POST` | `/api/documents/upload` | Upload a PDF (simulated) |
| `GET` | `/api/documents/{id}/pages` | Get page breakdown |
| `POST` | `/api/documents/{id}/ask` | Ask a question |
| `GET` | `/api/history` | Get query history |

### Ask a question

```http
POST /api/documents/doc-1/ask
Content-Type: application/json

{
  "question": "What were the empirical results on low-contrast scanned documents?"
}
```

**Response (found)**
```json
{
  "found": true,
  "answer": "When evaluated on scanned document test sets...",
  "sources": [
    {
      "page_number": 18,
      "chunk_id": "chk-18-04",
      "snippet": "\"OCR degradation benchmarks...\"",
      "score": 0.79,
      "top_offset": 160
    }
  ]
}
```

**Response (not found)**
```json
{
  "found": false,
  "answer": "",
  "sources": []
}
```

---

## Connecting the Frontend

The Vite dev server runs on `http://localhost:5173` by default. CORS is
already configured to allow requests from that origin.

To wire the frontend to the backend, update the base URL used in the
frontend's API calls from the mock data imports to:

```
http://localhost:8000/api
```

---

## Retrieval & Question Answering Pipeline

Folio uses an advanced local-first multimodal RAG (Retrieval-Augmented Generation) pipeline:

1. **Ingestion & Parsing (`ingestion/`)**:
   - `pdf_parser.py`: Native text extraction via PyMuPDF with Tesseract OCR fallback for scanned pages and embedded figure OCR.
   - `chunker.py`: 120-word overlapping chunks (20-word overlap) restricted strictly to page boundaries to guarantee page-accurate citations.
   - **Context-Enriched Chunks (Step 4)**: Automatically prepends the document title, detected section headings, or figure captions into an `index_text` attribute used strictly for embeddings and BM25, while preserving the raw original chunk text in `text` for LLM generation and citations.

2. **Embeddings & Vector Store (`retrieval/`)**:
   - `embedder.py`: High-performance dense retrieval using `BAAI/bge-base-en-v1.5` (768 dimensions), utilizing BGE query instruction prefixes on questions.
   - `vector_store.py`: Embedded local Qdrant instance stored at `backend/storage/qdrant`.

3. **Hybrid Search (`retrieval/hybrid.py`)**:
   - Combines dense semantic retrieval (top 20) with tokenized keyword search via `BM25Okapi` (top 20).
   - Fuses ranked lists using Reciprocal Rank Fusion (RRF, $k=60$).
   - Preserves original cosine similarity scores for API responses.

4. **Optional Cross-Encoder Reranker (`retrieval/reranker.py`)**:
   - `BAAI/bge-reranker-base` cross-encoder for deep sequence scoring.
   - Defaulted to `off` (`ENABLE_RERANKER=false`) to avoid CPU latency and cross-encoder topic bias on isolated chunk fragments.

5. **Grounded Generation (`rag/answerer.py`)**:
   - Sends the top 8 context chunks to Gemini (`gemini-3.5-flash-lite`, temperature 0).
   - Grounded prompt forces the model to cite page numbers (`[page X]`) and return `NOT_FOUND` when the question cannot be answered from the document context.

---

## Environment Variables

| Variable | Default | Purpose |
| :--- | :---: | :--- |
| `GEMINI_API_KEY` | *(required)* | Google Gemini API key for question answering |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model name |
| `ENABLE_BM25` | `true` | Toggle BM25 keyword search fusion in `hybrid_search()` |
| `ENABLE_ENRICHED_CHUNKS` | `true` | Toggle title + section heading + caption chunk enrichment |
| `ENABLE_RERANKER` | `false` | Toggle local cross-encoder reranking |
| `RERANK_CANDIDATES` | `12` | Number of candidates fed to cross-encoder if enabled |
| `STRICT_PROMPT` | `0` | Set `1` to use the legacy strict prompt |

---

## Running Evaluation & Ingestion

### Windows Checklist
> [!IMPORTANT]
> **Single-Process Qdrant Lock**: The embedded Qdrant vector store (`storage/qdrant`) can only be opened by one process at a time. Always **stop the FastAPI dev server (`uvicorn`)** before running evaluation or ingestion scripts.

### How to Re-Ingest a Document
```powershell
cd backend
.\venv\Scripts\python.exe -m ingestion.pipeline storage/uploads/Research_Paper.pdf
```

### How to Run Evaluation
```powershell
# 1. Fast retrieval-only evaluation on the paraphrase test set (free, fast, no Gemini calls):
.\venv\Scripts\python.exe -m evaluation.run_baseline --questions evaluation/questions_paraphrase.json --skip-ingest

# 2. End-to-end evaluation with LLM answer generation:
.\venv\Scripts\python.exe -m evaluation.run_baseline --questions evaluation/questions_paper.json --with-answers --delay 4 --skip-ingest
```
