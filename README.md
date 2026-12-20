# PulseAI

PulseAI is a full-stack AI note assistant. You can capture notes (text, file upload, or voice), get structured AI analysis (summary, action items, keywords, category), and ask questions over your own notes.

Built as a portfolio project to demonstrate applied AI engineering: FastAPI + Postgres + Redis + Kafka/Redpanda, async processing, RAG, LLM integration, and production-style auth/reliability patterns.

## What it does

1. Sign up with email + password, verify with a 6-digit code (no link), then sign in.
2. Create a note by typing, uploading a file (TXT/MD/CSV/JSON/log/PDF/DOCX), or recording/uploading voice.
3. Voice audio is transcribed to text (Groq Whisper), you can edit it, then save it as a note.
4. Notes are stored in Postgres (per-user) and processed asynchronously.
5. A worker consumes events (Kafka/Redpanda), analyzes notes via the model service (with safe fallback), and stores results.
6. You can search/ask your notes (RAG) and use the assistant/agent mode.

The UI shows product information only (no internal IDs/queue/provider internals).

## Implemented features

- **Auth (JWT cookie):** register, email verification code, login, logout, `/me`, forgot/reset password (6-digit code via Brevo). No Google OAuth.
- **Security/abuse controls:** HttpOnly JWT cookie (+ server-side validation), per-user data ownership (`owner_id` scoping), per-user daily quotas (notes/ask/agent/reindex/transcribe). Demo global caps are planned (see below).
- **Notes API:** create/list/get/delete notes; idempotent create (`Idempotency-Key`).
- **Attachments:** `POST /api/attachments/extract` extracts text from TXT/MD/CSV/JSON/log/PDF/DOCX (max 5 MB) into editable note text.
- **Voice notes:** `POST /api/notes/transcribe` transcribes uploaded/recorded audio via Groq Whisper; transcript is editable before saving. Audio is not stored.
- **Async pipeline:** transactional outbox + worker, retries/backoff, dedupe/atomic claim, DLQ handling, and automatic recovery of notes left in `processing` after a worker crash or failed status update.
- **RAG/Ask:** pgvector chunk storage + semantic/lexical retrieval, grounded Q&A (`/api/rag/search`, `/api/rag/ask`) with Groq when configured and retrieval fallback otherwise.
- **Agent:** LangGraph `plan -> tool -> answer -> guardrail` with allowlisted tools (`search_notes`, `recent_notes`).
- **Frontend:** React + TypeScript + Vite + Tailwind + TanStack Query + Zod.

### Model/AI behavior (important)

There are three separate model paths:

- **Groq (remote):** chat answers and Whisper transcription. Used when `GROQ_API_KEY` is set; otherwise RAG uses its retrieval fallback.
- **Model service (local, trained):** `model-service` serves `POST /analyze` and `POST /embed`. It loads the trained Hugging Face artifacts under `ml/artifacts/` from its dedicated image. `/analyze` serves the fine-tuned category transformer and a fine-tuned T5 summarizer for long notes. The category transformer is promoted because it clearly beats the baseline on held-out test data. The summarizer is a working fine-tuning demo: its sealed test ROUGE-L does not beat the extractive baseline yet, so do not treat it as production-quality. Summaries for notes shorter than 25 words intentionally use extractive rules. Action-item and keyword extraction remain deterministic rules by design; no trained extraction model is included yet.
- **Embeddings:** the backend calls `model-service/embed` for `sentence-transformers/all-MiniLM-L6-v2` vectors. If the service is unavailable it falls back to deterministic hash vectors so the API never breaks.

The category transformer and pretrained embeddings are the primary learned paths. The summarizer is loaded and versioned but remains a demo until more real reference summaries improve held-out ROUGE. Rules are used for short-note summaries, action items/keywords, and as a safety fallback. In the Kubernetes lab, `ANALYZER_ENGINE=hf` is set in the ConfigMap and the model-service image includes PyTorch/transformers plus the trained artifacts. Full validation/test numbers are in `ml/README.md` and `ml/artifacts/evaluation.json`.

## Tech stack

- **Frontend:** React, TypeScript, Vite, Tailwind CSS, TanStack Query, Zod
- **Backend:** Python, FastAPI, SQLAlchemy, Alembic, Pydantic
- **Data/Infra:** PostgreSQL (+ pgvector), Redis, Kafka/Redpanda
- **AI/ML:** Groq (chat + Whisper), Hugging Face / sentence-transformers, scikit-learn/PyTorch (training experiments), LangGraph
- **Services:** worker, model-service

## Local development

### Prerequisites
- Python 3.12+
- Node.js 20+
- Docker (for Postgres/Redis/Redpanda) or local equivalents

### 1) Start infra (Docker)
```powershell
docker compose up -d
```
Default local ports: Postgres `localhost:5433`, Redis `6379`, Redpanda `19092`.

### 2) Configure env
Create local env files (gitignored):
- `backend/.env` (copy from `backend/.env.example`)
- `frontend/.env` if needed (`VITE_API_URL=http://127.0.0.1:8000`)

Important backend env vars:
- `DATABASE_URL` (use Docker pgvector Postgres on `localhost:5433`)
- `JWT_SECRET_KEY` (set a strong value)
- `TOKEN_XOR_KEY` (cookie obfuscation key; defense-in-depth)
- `COOKIE_SECURE=false`, `COOKIE_SAMESITE=lax` for local dev
- `GROQ_API_KEY` for AI answers + voice transcription
- `GROQ_MODEL` (default `openai/gpt-oss-20b`) and `GROQ_WHISPER_MODEL` (`whisper-large-v3-turbo`)
- `BREVO_API_KEY`, `BREVO_SENDER_EMAIL`, `BREVO_SENDER_NAME` for email codes (if not set, codes are logged in dev)

### 3) Backend
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
$env:PYTHONPATH='.'; .\.venv\Scripts\python -m alembic upgrade head
$env:PYTHONPATH='.'; uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### 4) Worker (optional but recommended for async processing)
```powershell
cd backend
.\.venv\Scripts\python ..\worker\run.py
```

### 5) Frontend
```powershell
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

UI: http://127.0.0.1:5173  
API: http://127.0.0.1:8000/healthz

## API (main)

- `GET /healthz`, `GET /readyz`
- Auth: `POST /api/auth/register`, `/verify-email`, `/resend-verification`, `/login`, `/forgot-password`, `/reset-password`, `/logout`, `GET /api/auth/me`
- Notes: `POST /api/notes`, `GET /api/notes`, `GET /api/notes/{id}`, `DELETE /api/notes/{id}`
- Attachments: `POST /api/attachments/extract`
- Voice: `POST /api/notes/transcribe`
- RAG: `POST /api/rag/search`, `POST /api/rag/ask`, `POST /api/rag/reindex`, `GET /api/rag/reindex/{job_id}`
- Agent: `POST /api/agent/run`

## Testing

Backend:
```powershell
cd backend
$env:PYTHONPATH='.'; .\.venv\Scripts\python -m pytest -q
```

Frontend:
```powershell
cd frontend
npm run build
```

## Demo limits / abuse protection

This is a public portfolio demo. Per-user daily limits are enforced for notes, ask, agent, reindex, and voice transcription. Auth endpoints (`register`, `login`, `verify-email`, `resend-verification`, `forgot-password`, `reset-password`) use fixed-window rate limits per IP **and** per email (configurable via `AUTH_*_LIMIT` / `AUTH_*_WINDOW_SECONDS`), returning `429` with a friendly message and `Retry-After`. Global demo caps (e.g. shared daily AI/email quotas with a friendly "try again tomorrow" message) are planned to further protect free-tier API usage.

## Local Kubernetes lab (learning)

A full local Kubernetes setup lives in [`infra/k8s/README.md`](infra/k8s/README.md). It uses `kind` + Docker and teaches Deployments, Services, ConfigMaps/Secrets, probes, StatefulSets/PVCs, Jobs, HPA, rollouts, and debugging. It is a learning environment, not a production deployment.

## Notes / roadmap

- [x] Auth (JWT cookie) + email verification/reset codes (Brevo)
- [x] Per-user ownership + per-user quotas
- [x] Notes CRUD + idempotency + cache
- [x] Async outbox/worker + model-service analysis
- [x] RAG + grounded ask + agent
- [x] File attachments
- [x] Voice notes (transcribe -> edit -> save)
- [x] Auth/IP rate limits (register/login/verify/resend/forgot/reset)
- [x] Local Kubernetes lab (kind) + learning guide
- [ ] Global demo quota caps across AI/email actions
- [ ] CI quality gates / deployment hardening

## License

Proprietary. All rights reserved. See `LICENSE` (portfolio viewing only; no reuse/copy/distribution without written permission).
