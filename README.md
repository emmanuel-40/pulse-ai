# PulseAI

PulseAI is an AI meeting/voice-note assistant built as a full-stack, AI-engineering portfolio project.

A user uploads audio or pastes text. The system processes it asynchronously, stores structured results, and uses an LLM agent to answer questions over the saved notes.

## What this project will show

- Python + FastAPI backend
- PostgreSQL + SQLAlchemy + Alembic
- Data wrangling / labeling + pandas / scikit-learn baseline
- TensorFlow/Keras deep learning classifier
- Hugging Face transformer / NLP
- RAG (embeddings + pgvector retrieval)
- LangGraph agent with tools
- Text-to-speech (browser SpeechSynthesis + Python TTS service)
- MLOps (MLflow tracking, evaluation, model card, versioned artifacts)
- Kafka event-driven pipeline (Aiven in cloud, Redpanda locally)
- Docker + local Kubernetes manifests (kind/minikube)
- React/Vite frontend (Vercel) + Render deployment

## Free deployment plan

- Frontend: Vercel
- Backend API: Render free
- Worker: Render free
- Database: Neon Postgres (pgvector)
- Kafka: Aiven free tier (or local Redpanda during dev)
- Model inference: Hugging Face Spaces (small models)
- LLM: Groq (OpenAI-compatible API)
- Kubernetes: local only (no paid cluster)

Cold starts are acceptable. You can add UptimeRobot later.

## Senior-engineering concerns (built in from the start)

- **Idempotency:** create/process requests use idempotency keys so retries do not create duplicate jobs.
- **Deduplication:** Kafka consumers track event IDs to handle at-least-once delivery safely.
- **Concurrency guards:** job state updates use atomic DB conditions (only valid transitions succeed).
- **Race-condition protection:** unique DB constraints + transactional updates for critical writes.
- **Caching:** Redis read-through cache for expensive/read-heavy responses; cache invalidation on updates.
- **Optimizations:** indexes, pagination, lightweight deployed models, async worker pipeline.
- **Reliability:** timeouts, retries with backoff, dead-letter handling, structured logs, health/readiness checks.

## Repo layout

```text
backend/        FastAPI API
worker/         Async event consumer/processor
model-service/  ML inference/TTS service (HF Spaces friendly)
frontend/       React + Vite UI
ml/             Data prep, training, evaluation, MLflow
infra/          docker-compose + k8s manifests
docs/           Architecture, model card, runbook
```

## Milestone 1 (current)

- Repo scaffold
- FastAPI health endpoint
- Postgres + SQLAlchemy + Alembic foundation
- Docker Compose for local infra (optional)
- Basic React page that calls the API
- Initial tests

## Local run (Milestone 1)

You already have **PostgreSQL app** and **Redis in Docker**. Use them.

### 1) Database
Create a database named `pulseai` in your PostgreSQL app.

### 2) Redis
Make sure your Redis Docker container is running and note its port (default `6379`).

### 3) Env
Create local env files (they are gitignored):

- `backend/.env` (use your Postgres/Redis values)
- `frontend/.env`

See `docs/environment.md` for local and production env setup.

### 4) Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
# create backend/.env from docs/environment.md
uvicorn app.main:app --reload
```

API: http://127.0.0.1:8000/healthz

### 5) Frontend

```powershell
cd frontend
npm install
npm run dev
```

UI: http://127.0.0.1:5173

### Optional local infra (if you want Docker to run everything)
```powershell
docker compose up -d
```
This starts Postgres + Redis + Redpanda. If you use your existing Postgres/Redis, only start Redpanda later when we add Kafka.
