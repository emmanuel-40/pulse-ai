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

## Architecture at a glance

### System context

```mermaid
flowchart LR
  U["User"] -->|HTTPS| FE["Vite frontend<br/>Vercel / local"]
  FE -->|HttpOnly auth cookies| API["FastAPI backend"]
  API --> DB[("Postgres<br/>pgvector")]
  API --> C[("Redis<br/>cache, quotas, codes, memory")]
  API -->|outbox event| Q[("Kafka / Redpanda")]
  Q --> W["Worker"]
  W --> MS["Model service<br/>/analyze + /embed"]
  W --> DB
  API --> MS
  API --> G["Groq<br/>chat + Whisper"]
  API --> B["Brevo<br/>six-digit codes"]
```

The backend owns all authorization and data access. Every note query is scoped to `owner_id`, and the browser never sees internal IDs, queue names, or provider details.

### Note lifecycle

```mermaid
sequenceDiagram
  participant U as User
  participant FE as Frontend
  participant API as Backend
  participant DB as Postgres
  participant W as Worker
  participant MS as Model service

  U->>FE: Type, upload, or record
  FE->>API: POST /api/notes (transcribe first for voice)
  API->>DB: Note + outbox event in one transaction
  API-->>FE: Created (Queued)
  W->>DB: Claim event, set Working
  W->>MS: /analyze and /embed
  MS-->>W: Summary, category, embedding
  W->>DB: Save analysis + embedded chunks, set Ready
  FE->>API: Poll notes
  API-->>FE: Ready note with analysis
```

Uploads extract text first. Voice is transcribed to text first. Only text is saved, and all three paths share the same chunking and embedding flow.

### Assistant graph

```mermaid
flowchart TD
  A["Request"] --> P{"Planner"}
  P -->|search_notes| S["Search note chunks"]
  P -->|recent_notes| R["Load recent notes"]
  S --> E{"Useful context?"}
  R --> E
  E -->|"no, steps left"| P
  E -->|yes| G["Grounded answer"]
  G --> X["Guardrail: strip IDs, ensure answer"]
  X --> OUT["Answer + excerpts"]
```

The planner can use Groq JSON planning when `AGENT_LLM_PLANNER=true`. By default it uses rules to avoid an extra API call on free tiers. Either way, tools are allowlisted and facts come only from saved notes.

### Repository map

```mermaid
flowchart TB
  subgraph FE["frontend/"]
    UI["Vite + React UI"]
  end
  subgraph BE["backend/"]
    API["FastAPI API"]
    CORE["config, auth, DB models, services"]
  end
  subgraph W["worker/"]
    RUN["run.py<br/>outbox and broker consumer"]
  end
  subgraph MS["model-service/"]
    INF["/analyze + /embed<br/>heavy HF runtime"]
  end
  subgraph ML["ml/"]
    DATA["data + training + evaluation"]
    ART["artifacts"]
  end
  subgraph K8S["infra/k8s/"]
    YAML["manifests + Kustomize"]
  end

  UI --> API
  API --> CORE
  API -->|outbox event| RUN
  RUN --> INF
  API --> INF
  DATA --> ART
  ART --> INF
  YAML --> API
  YAML --> RUN
  YAML --> INF
```

`ml/` is for training and evaluation. `worker/` and `model-service/` are separate runtime processes. They sit outside `backend/` because they have their own entrypoints, images, and deployment lifecycles.

## Implemented features

- **Auth (JWT cookie):** register, email verification code, login, logout, `/me`, forgot/reset password (6-digit code via Brevo). No Google OAuth.
- **Security/abuse controls:** HttpOnly access + refresh cookies (short-lived access JWT, rotating refresh token stored server-side), per-user data ownership (`owner_id` scoping), per-user and global daily demo caps (notes, AI answers, voice transcription, reindex, email codes), plus auth endpoint rate limits.
- **Notes API:** create/list/get/delete notes; idempotent create (`Idempotency-Key`).
- **Attachments:** `POST /api/attachments/extract` extracts text from TXT/MD/CSV/JSON/log/PDF/DOCX (max 5 MB) into editable note text.
- **Voice notes:** `POST /api/notes/transcribe` transcribes uploaded/recorded audio via Groq Whisper; transcript is editable before saving. Audio is not stored.
- **Async pipeline:** transactional outbox + worker, retries/backoff, dedupe/atomic claim, DLQ handling, and automatic recovery of notes left in `processing` after a worker crash or failed status update.
- **RAG/Ask:** pgvector chunk storage + semantic/lexical retrieval, grounded Q&A (`/api/rag/search`, `/api/rag/ask`) with Groq when configured and retrieval fallback otherwise.
- **Agent:** LangGraph `plan -> tool -> (retry) -> answer -> guardrail`. the planner can optionally use Groq JSON planning (`AGENT_LLM_PLANNER=true`; extra API call, off by default for free tiers) with a rule-based fallback, tools are allowlisted (`search_notes`, `recent_notes`), an empty first retrieval retries with the other tool, and short conversation memory (cached per user, TTL-based) helps follow-up questions. Memory is used only to understand the question; all facts still come from saved notes. Configurable via `AGENT_LLM_PLANNER`, `AGENT_MAX_TOOL_STEPS`, `AGENT_MEMORY_ENABLED`, `AGENT_MEMORY_TTL_SECONDS`.
- **Frontend:** React + TypeScript + Vite + Tailwind + TanStack Query + Zod.

### Model/AI behavior (important)

There are three separate model paths:

- **Groq (remote):** chat answers and Whisper transcription. Used when `GROQ_API_KEY` is set; otherwise RAG uses its retrieval fallback.
- **Model service (dedicated trained service):** `model-service` serves `POST /analyze` and `POST /embed`. It loads the trained Hugging Face artifacts under `ml/artifacts/` from its dedicated image. `/analyze` uses the **fine-tuned category transformer** (main classifier; promoted because it clearly beats the baseline on held-out test data) and summarization routing by environment: **local/dev prefers the fine-tuned T5 summarizer first** (then HF/Groq), while **production uses Groq only** and has no extractive fallback. If no summarizer can produce a summary in production, the note processing fails instead of inventing a rule-based summary. The fine-tuned summarizer is a working demo (its sealed test ROUGE-L does not beat the extractive baseline yet on long notes), so production defaults to Groq quality when available. Action-item and keyword extraction remain deterministic rules by design; no trained extraction model is included yet.
- **Embeddings:** the backend calls `model-service/embed` for `sentence-transformers/all-MiniLM-L6-v2` vectors. If the service is unavailable it falls back to deterministic hash vectors so the API never breaks.

The category transformer and pretrained embeddings are the primary learned paths. The summarizer is loaded and versioned but remains a demo until more real reference summaries improve held-out ROUGE. Rules are used for short-note summaries in local/dev only, and for action items/keywords. In the Kubernetes lab, `ANALYZER_ENGINE=hf` is set in the ConfigMap and the model-service image includes PyTorch/transformers plus the trained artifacts. Full validation/test numbers are in `ml/README.md` and `ml/artifacts/evaluation.json`.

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
- `ACCESS_TOKEN_EXPIRE_MINUTES=15`, `REFRESH_TOKEN_EXPIRE_DAYS=30`
- `AUTH_COOKIE_NAME=pulseai_access`, `REFRESH_COOKIE_NAME=pulseai_refresh`
- `COOKIE_SECURE=false`, `COOKIE_SAMESITE=lax` for local dev (`true` / `none` for cross-domain production)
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

`VITE_API_URL` selects the backend: local dev defaults to `http://127.0.0.1:8000`, production builds default to `https://pulse-ai-3c4l.onrender.com`, and an empty value uses the same-origin `/api` proxy (local Kubernetes lab). Set `VITE_API_URL` to override either.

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

This is a public portfolio demo. Per-user **and** global daily limits are enforced for notes, Ask + Assistant chat (shared), voice transcription, reindex, and Brevo email codes, with friendly "try again tomorrow" messages on `429`. There is also a per-user **total daily action budget** (`DAILY_TOTAL_LIMIT`, default 10) across note creation, transcription, Ask, Agent, and reindex (plus global total cap). Auth endpoints (`register`, `login`, `verify-email`, `resend-verification`, `forgot-password`, `reset-password`, `refresh`) use fixed-window rate limits per IP (and per email where applicable), configurable via `AUTH_*_LIMIT` / `AUTH_*_WINDOW_SECONDS`, returning `429` with `Retry-After`. A broad per-IP throttle (`GENERAL_RATE_LIMIT` / `GENERAL_RATE_WINDOW_SECONDS`) counts every `/api` request (health probes and CORS preflight are exempt) so a stranger rapidly pressing buttons cannot overwhelm the free-tier process.

## Free-tier hosting map (honest 2026 reality)

A free public demo is possible, but **not every component has a free home**:

```mermaid
flowchart LR
  V["Vercel Hobby<br/>Vite UI"] --> R["Render free<br/>API + in-process worker"]
  R --> N[("Neon Free<br/>Postgres + pgvector")]
  R --> U[("Upstash Free<br/>Redis")]
  R --> G["Groq<br/>chat + Whisper"]
  R --> B["Brevo<br/>email codes"]
  LOCAL["Free demo only<br/>local or mocked model service"] -. optional .-> R
```

| Component | Free option | Caveat |
|---|---|---|
| Vite/React frontend | Vercel Hobby | Personal/non-commercial use only; cold builds and bandwidth limits apply. |
| FastAPI backend | One Render free web service | 0.1 CPU / 512 MB, sleeps after inactivity, no persistent disk. |
| Postgres + pgvector | Neon Free | 1 GB storage/project, 100 CU-hours/month; enable `vector`. Render free DB expires after 30 days. |
| Redis | Upstash Free | 250 MB / 500K commands per month; use for cache, quotas, rate limits, and agent memory. |
| Queue/jobs | Postgres outbox in web process | Set `INPROCESS_WORKER_ENABLED=true` and `EVENT_BROKER=memory`. No separate free Render worker and no always-free managed Kafka. |
| AI chat | Groq `openai/gpt-oss-20b` | Free tier is rate-limited (~10 RPM / 100 RPD per docs); check your dashboard. |
| Email | Brevo Free | 300 emails/day. |
| Model service | Not free | The CPU/torch image with ~3.4 GB HF artifacts does not fit free tiers. For the free demo only, run it locally or mock `/analyze` + `/embed`. **In production it is a normal hosted service, not a missing component.** |

Recommended free setup: Vercel, Render, Neon, Upstash, Groq, and Brevo, with `EVENT_BROKER=memory`, `INPROCESS_WORKER_ENABLED=true`, and a local or mocked model service. The kind lab remains the full-fidelity reference architecture.

Live demo: [pulseai-site.vercel.app](https://pulseai-site.vercel.app), backed by `https://pulse-ai-3c4l.onrender.com`. A free UptimeRobot monitor checks `https://pulse-ai-3c4l.onrender.com/healthz` every 5 minutes (HEAD or GET) to keep Render awake and send a `PING` to Upstash Redis. See [`docs/hosting.md`](docs/hosting.md) for the exact settings.

### Production: every component is hosted

Free tier is a demo constraint, not the product design. A production deployment keeps all components, including the model service:

```mermaid
flowchart LR
  FE["Vercel / CDN<br/>frontend"] --> API["Render / Cloud Run / ECS<br/>FastAPI backend"]
  API --> PG[("Managed Postgres<br/>pgvector")]
  API --> RD[("Managed Redis")]
  API --> Q[("Managed Kafka<br/>or Postgres outbox")]
  Q --> W["Worker service"]
  W --> MS["Model service<br/>paid container, 4 GB+ RAM"]
  API --> MS
  API --> G["Groq"]
  API --> B["Brevo"]
```

The model service is deployed from `model-service/Dockerfile` with `ml/artifacts/` baked in. Set `MODEL_SERVICE_URL` on the backend and worker to its internal service URL. Suitable hosts include Render paid web service, Railway, Fly.io, Cloud Run, AWS ECS, or a paid Hugging Face Docker Space. The kind manifests show the same service shape you would adapt for a real cluster. For step-by-step Render, Vercel, Neon, and Upstash instructions, see [`docs/hosting.md`](docs/hosting.md).

Important hosting clarifications:

- A second free Render account does **not** help. Each free web service is still 0.1 CPU / 512 MB RAM, which cannot load this image.
- Render free tier is for the demo API, not the trained model service. Use a paid Render service with at least 4 GB RAM for the model service.
- Hugging Face free personal accounts can host **Static Spaces** only. Docker and Gradio compute Spaces require PRO, Team, or Enterprise. Our FastAPI model service is a Docker compute service, so it needs a paid Hugging Face plan there.
- Prefer the same paid Render account for backend, worker, and model service. That keeps private networking and secrets simple. A different account is possible, but you would expose a public URL and should add authentication.

Official limit docs: [Vercel](https://vercel.com/docs/limits), [Render](https://render.com/docs/free), [Neon](https://neon.com/docs/introduction/plans), [Upstash](https://upstash.com/pricing/redis.md), [Groq](https://console.groq.com/docs/rate-limits), [Brevo](https://help.brevo.com/hc/en-us/articles/208580669-What-are-the-limits-of-the-Free-plan).

## CI/CD

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on every push and pull request to `main`:
- **Backend:** critical Ruff checks (`E9,F63,F7,F82`) and the full pytest suite (SQLite in-memory, no external services needed).
- **Frontend:** `npm ci`, TypeScript check, and Vite production build.

Render's auto-deploy is set to **After CI Checks Pass** (`autoDeployTrigger: checksPass` in `render.yaml`, or Dashboard -> Settings -> Auto-Deploy). It detects the GitHub Actions checks on each commit and deploys only when all of them pass.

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
- [x] Global + per-user demo quota caps across AI/email actions (Groq chat, Whisper, Brevo codes, notes/reindex)
- [x] CI quality gates / deployment hardening

## License

Proprietary. All rights reserved. See [LICENSE](LICENSE) (portfolio viewing only; no reuse/copy/distribution without written permission).
