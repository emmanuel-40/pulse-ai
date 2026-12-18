# PulseAI

PulseAI is a full-stack AI note processing platform. It accepts notes through a web UI, processes them asynchronously, and returns structured AI analysis (summary, action items, keywords, and category) with reliable backend engineering patterns.

This project is built as a portfolio project to demonstrate applied AI engineering: API design, async event processing, caching, ML/NLP integration, model training/fine-tuning, and production-style reliability controls.

## What PulseAI does

1. A user creates a note in the React UI.
2. The FastAPI backend validates and stores the note in Postgres.
3. The same transaction writes an outbox event (`note.created`) for async processing.
4. A worker publishes/consumes events (in-memory broker locally, Kafka/Redpanda adapter supported).
5. The worker calls the model service for analysis, with a safe local fallback if the model service is unavailable.
6. The analysis is stored in Postgres and shown in the UI.

The UI shows product information only (note, status, summary, action items, keywords, category). Internal IDs/keys are not exposed.

## Implemented features

- FastAPI backend with health/readiness endpoints (`/healthz`, `/readyz`)
- Notes API with pagination (`POST /api/notes`, `GET /api/notes`, `GET /api/notes/{id}`)
- File attachments: `POST /api/attachments/extract` reads TXT/MD/CSV/JSON/log/PDF/DOCX (max 5 MB) into editable text before saving a note
- PostgreSQL + SQLAlchemy + Alembic migrations
- Idempotent create requests using `Idempotency-Key` + request fingerprint (safe retries, `409` on key reuse with different payload)
- Redis read-through cache for note list/detail with versioned invalidation and graceful fallback
- Transactional outbox pattern for reliable event publishing
- Background worker with dedupe (`processed_events`), atomic claim (`pending -> processing`), retries with exponential backoff + jitter, and dead-letter handling
- Separate model-service (`POST /analyze`) for AI analysis
- React + TypeScript + Tailwind + TanStack Query + Zod frontend with a capture panel, upload/dropzone, paged “All notes” library, truncated notes with expand, and two ask modes

## AI/ML (current)

PulseAI uses a hybrid, honest AI approach:

- **Pretrained transformer inference:** Hugging Face summarization pipeline support (configurable) for note summarization.
- **Fine-tuned category classifier (Track A):**
  - Labeled dataset (`ml/data/notes_labeled.jsonl`) and reproducible train/val/test split.
  - Baseline: TF-IDF + Logistic Regression (scikit-learn).
  - Fine-tuned transformer: DistilBERT sequence classification (Hugging Face Transformers).
  - Evaluation metrics saved to artifacts (accuracy/macro F1).
- **Fine-tuned summarization PoC (Track B):**
  - Small labeled summary dataset (`ml/data/summaries_labeled.jsonl`).
  - Fine-tuned T5-small summarization proof of concept on CPU.
- **Model versioning + fallback:** responses include `model_version`; model-service/worker fall back to rules when ML models are unavailable.
- **RAG foundation (Track C):** notes are chunked deterministically, embedded with `all-MiniLM-L6-v2` (384 dimensions), and stored in pgvector with an HNSW cosine index.
- **Grounded Q&A:** `/api/rag/search` and `/api/rag/ask` use semantic retrieval with a lexical fallback; Groq is used when configured, otherwise answers come from a safe retrieval fallback. In the UI, **Find in notes** searches note text directly; **Assistant** understands the request and chooses between searching notes and listing recent notes.
- **Async reindex:** `POST /api/rag/reindex` queues a DB-backed job (atomic claim, retries with backoff/jitter) and the worker rebuilds chunks off the request path; `GET /api/rag/reindex/{job_id}` reports status without exposing job details in the UI.
- **LangGraph agent practice:** `POST /api/agent/run` runs a validated `plan -> tool -> answer -> guardrail` graph. Tools are allowlisted (`search_notes`, `recent_notes`), outputs are schema-validated, and internal IDs are stripped before responses leave the API.

Note: this project uses pretrained models and small fine-tuning experiments. It does not claim training a foundation/LLM model from scratch.

## Reliability and safety

- Idempotency keys for safe retries
- Transactional outbox (no "saved note but lost event" gap)
- Dedupe and atomic status transitions to prevent double processing
- Retry backoff with jitter and dead-letter path for failed events
- Bounded retries with jitter for Groq and model-service transient failures; auth/validation errors are never retried
- DB statement timeout to prevent slow queries from hanging requests
- Input validation (Pydantic/Zod) and bounded model inputs
- Timeouts/fallbacks around model inference
- No secrets committed; local `.env` files are gitignored
- Internal technical IDs/keys are kept out of the UI

## Tech stack

- **Frontend:** React, TypeScript, Vite, Tailwind CSS, TanStack Query, Zod
- **Backend:** Python, FastAPI, SQLAlchemy, Alembic, Pydantic
- **Data/Infra:** PostgreSQL, Redis, Kafka/Redpanda adapter (Aiven-ready)
- **AI/ML:** Hugging Face Transformers, PyTorch, scikit-learn, pandas/numpy, LangGraph
- **Worker/Services:** Python worker, model-service (FastAPI)
- **Planned:** TTS, CI quality gates, Docker/Kubernetes deployment hardening

## Project structure

```text
backend/        FastAPI API, DB models, migrations, services, tests
worker/         Async outbox publisher/consumer worker
model-service/  AI analysis service (rules/HF/fine-tuned model loading)
frontend/       React + TypeScript UI
ml/             Datasets, training scripts, evaluation artifacts (local)
infra/          Infrastructure manifests
docs/           Environment and project docs
```

## Local development

### Prerequisites

- Python 3.12+
- Node.js 20+
- PostgreSQL (local app is fine)
- Redis (local Docker is fine)

### 1. Configure environment

Create local env files (gitignored):

- `backend/.env`
- `frontend/.env`

See `docs/environment.md` for local and production settings.

### 2. Run backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
.\.venv\Scripts\python -m alembic upgrade head
uvicorn app.main:app --reload
```

API: `http://127.0.0.1:8000/healthz`

### 3. Run worker

```powershell
cd backend
.\.venv\Scripts\python ..\worker\run.py
```

Use `--once` for a single poll cycle. `EVENT_BROKER=kafka` is the default; keep Redpanda running locally (or point to Aiven in production).

### 4. Run model service

```powershell
cd model-service
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload --port 8001
```

### 5. Run frontend

```powershell
cd frontend
npm install
npm run dev
```

UI: `http://127.0.0.1:5173`

## API (main endpoints)

- `GET /healthz` - liveness
- `GET /readyz` - readiness (DB check)
- `POST /api/notes` - create note (requires `Idempotency-Key`)
- `GET /api/notes?limit=&offset=` - list notes
- `GET /api/notes/{id}` - get note with analysis fields

Model service:

- `GET /healthz`
- `POST /analyze`

## Testing

Backend:

```powershell
cd backend
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python -m ruff check .
```

Frontend:

```powershell
cd frontend
npm run build
```

## Roadmap

- [x] Project scaffold + health checks
- [x] Notes API + idempotency + migrations
- [x] Redis caching + frontend notes UI
- [x] Async outbox/worker pipeline + dedupe/retries/DLQ
- [x] Model service integration
- [x] HF/ML training pipeline groundwork (category + summarization PoC)
- [x] pgvector embeddings + RAG retrieval
- [x] Groq LLM grounded Q&A (with retrieval fallback)
- [x] LangGraph tool-using agent (safe/allowlisted tools)
- [x] Bounded retries/timeouts + async RAG reindex jobs
- [x] File attachments + modern UI (paged library, expandable notes, clearer ask modes)
- [ ] Voice notes with transcription
- [ ] Evaluation and CI quality gates
- [ ] Deployment hardening (Vercel/Render/Neon/Aiven/HF Spaces) and local Kubernetes demo

## Notes

- Local development uses existing Postgres/Redis when available.
- Kafka/Redpanda is supported by adapter; local Docker availability depends on machine/network.
- ML artifacts are generated locally and ignored by git.