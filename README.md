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

## Milestone 1 (done)

- Repo scaffold
- FastAPI health endpoint
- Postgres + SQLAlchemy + Alembic foundation
- Docker Compose for local infra (optional)
- Basic React page that calls the API
- Initial tests

## Milestone 2 (done)

- `notes` table with UUID ids, status, timestamps, and indexes
- `idempotency_keys` table with a unique key and request fingerprint
- `POST /api/notes` requires an `Idempotency-Key` header
- Retrying the same request returns the same note instead of creating a duplicate
- Reusing a key with different content returns `409 Conflict`
- `GET /api/notes` supports `limit` and `offset` pagination
- `GET /api/notes/{id}` fetches one note
- Atomic status transition helper uses `UPDATE ... WHERE status = expected` so only one worker can win a state change
- Alembic migration applied to local Postgres
- 9 backend tests passing

### Run migrations

```powershell
cd backend
.\.venv\Scripts\python -m alembic upgrade head
```

### Create a note

```powershell
$headers = @{
  'Idempotency-Key' = 'idem-demo-0001'
  'Content-Type' = 'application/json'
}
$body = '{"title":"Demo","content":"My first note","source_type":"text"}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/notes -Headers $headers -Body $body
```

## Milestone 3 (done)

- Redis read-through cache for `GET /api/notes` and `GET /api/notes/{id}`
- Version-based list invalidation, so no `KEYS` scan is needed
- Item cache invalidation on create and status transitions
- Cache failures degrade gracefully, so Redis downtime does not break the API
- React UI to create notes with request keys handled internally
- React UI to list notes with status badges
- 13 backend tests passing and frontend production build passing

### Cache keys

```text
notes:list:version
notes:list:{version}:{limit}:{offset}
notes:item:{note_id}
```

Creating or changing a note increments the list version and deletes the item key. The old list cache becomes unreachable immediately.

### Verify Redis locally

```powershell
cd backend
.\.venv\Scripts\python -c "import redis; r=redis.Redis.from_url('redis://localhost:6379/0', decode_responses=True); print(sorted(r.keys('notes:*')))"
```

## Milestone 3.5 (done)

- Frontend migrated from JavaScript to TypeScript
- Tailwind CSS added for responsive styling
- Typed API client with Zod response validation
- TanStack Query manages server state and cache invalidation
- Components split into `ApiStatus`, `NoteForm`, `NoteList`, and `NoteCard`
- Idempotency keys are generated inside the client and are not shown to users
- TypeScript type checking and production build pass

## Milestone 4 (done)

- Transactional outbox writes `note.created` in the same database transaction as the note
- Worker publishes pending outbox events with retry backoff and a dead-letter path
- Kafka adapter supports local Redpanda and Aiven SASL settings
- In-memory broker keeps the full pipeline runnable locally without Docker networking
- Consumer deduplication uses a unique `processed_events.event_id` key
- Atomic claim moves a note from `pending` to `processing` only once
- Worker stores summary and keywords in `note_analyses`
- Failed events move notes to `failed` and publish to `pulseai.notes.dlq`
- API returns summary and keywords, so the UI shows the processing result
- 19 backend tests passing

## Milestone 5 (current)

- Added a separate `model-service/` FastAPI app with `POST /analyze`
- Model service returns summary, action items, keywords, category, and model version
- Worker calls the model service when available and falls back to local rules when it is not
- Added `action_items` and `category` to `note_analyses`, API responses, and the UI
- This keeps AI inference isolated from the main API and makes Hugging Face Spaces deployment easy later

### Run the model service

```powershell
cd model-service
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload --port 8001
```

### Run the worker

```powershell
cd backend
.\.venv\Scripts\python ..\worker\run.py --once
```

For a long running worker:

```powershell
.\.venv\Scripts\python ..\worker\run.py
```

Set `EVENT_BROKER=kafka` in the worker environment when Redpanda or Aiven is available. The default local adapter is `memory`.

### Event tables

```text
outbox_events
processed_events
note_analyses
```

The outbox is the source of truth for publishing. The processed event key is the source of truth for deduplication.

## Local run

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
