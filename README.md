# DocuMind

RAG-based Q&A over PDFs/books and Python codebases. Every answer cites its sources (page numbers for PDFs, files and line ranges for code).

**Stack:** Python, FastAPI, PostgreSQL + pgvector, Celery + Redis, Anthropic API (answers and summaries), fastembed (local embeddings), React (Vite), Docker.

## How it works

```
Upload (.pdf / .zip)
   |  FastAPI saves the file, creates a documents row, queues a Celery job
   v
Celery worker  (progress 0-100 written to the DB, UI polls it)
   PDF : extract text -> structure-aware chunks (headings, overlap, page numbers)
   Code: AST parse -> routes, models, dependency graph, per-file summaries, source windows
   -> embeddings (384-dim vectors) -> stored in pgvector (HNSW index, cosine distance)
   -> hierarchical summaries: chunk groups -> section summaries -> document summary
   v
Ask a question
   route:    LLM classifies SPECIFIC or BROAD
   specific: top-k nearest chunks        broad: document summary + nearest section summaries
   -> numbered context -> Claude -> streamed back over Server-Sent Events
   -> tokens and cost logged per request
```

Security: JWT auth, bcrypt password hashing, every vector search filtered by `user_id`, other users' documents return 404, upload size and file-type checks, the zip is read in memory (never extracted to disk), the prompt tells the model to ignore instructions found inside documents.

## Run it

```bash
# 1. databases (Postgres+pgvector on 5433, Redis on 6380)
docker compose up -d

# 2. backend
cd backend
python -m venv venv && source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # then put your ANTHROPIC_API_KEY in .env
uvicorn app.main:app --reload                         # http://localhost:8000/docs

# 3. worker (new terminal, same venv, from backend/)

python -m celery -A app.tasks:celery_app worker --loglevel=info --pool=solo
# 4. frontend (new terminal)
cd frontend && npm install && npm run dev                 # http://localhost:5173
```

Notes:
- The first upload downloads the embedding model (~130 MB) once. The first question after a restart is slower for the same reason.
- LLM: set `LLM_PROVIDER=openai` with a free Gemini or Groq key (see `.env.example`), or `LLM_PROVIDER=anthropic` with an Anthropic key. Without a key, uploads still index, but summaries are skipped and asking returns a clear 503.
- Set `PRICE_INPUT_PER_MTOK` / `PRICE_OUTPUT_PER_MTOK` in `.env` to your model's real prices so cost tracking is accurate.
- Everything in containers: `docker compose --profile full up --build`.
- Tests: `pip install -r requirements-dev.txt && pytest`.

## API

| Method | Path | What it does |
|---|---|---|
| POST | /auth/register, /auth/login | Create account, get JWT (login is form data: username = email) |
| GET | /auth/me | Current user |
| POST | /documents | Upload .pdf or .zip, starts background processing |
| GET | /documents, /documents/{id} | List / status with progress |
| DELETE | /documents/{id} | Delete document and its vectors |
| POST | /ask | Answer with sources and usage |
| POST | /ask/stream | Same, streamed (events: route, sources, token, done, error) |
| GET | /usage | Tokens and cost totals |

## Project layout

```
backend/app/
  main.py config.py database.py models.py schemas.py security.py deps.py tasks.py
  routers/   auth.py documents.py chat.py
  services/  extract.py chunking.py embeddings.py code_analyzer.py
             summarize.py ingest.py rag.py llm.py usage.py
frontend/src/  App.jsx api.js components/{Auth,Sidebar,Chat}.jsx
```
