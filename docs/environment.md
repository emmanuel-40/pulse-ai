## Environment setup

This project uses environment variables. Never commit real secrets.

```mermaid
flowchart LR
  subgraph Local["Local development"]
    ENV["backend/.env<br/>gitignored"]
    FEENV["frontend/.env<br/>gitignored"]
  end
  subgraph Hosted["Hosted environments"]
    SEC["Platform secret manager<br/>Render, Vercel, Neon, Upstash"]
  end
  SET["app/core/config.py<br/>pydantic-settings"] --> APP["FastAPI app"]
  ENV --> SET
  FEENV --> VITE["Vite build"]
  SEC --> SET
  SEC --> VITE
```

The same variable names are used in every environment. Local `.env` files exist only for convenience and are ignored by Git.

## Local (your current setup)

Use Redis + Redpanda (Kafka) + pgvector Postgres in Docker.

### 1. Start local infra

```powershell
docker compose up -d postgres redis redpanda
```

`docker-compose.yml` maps pgvector Postgres to host port `5433` (to avoid conflicts with an existing local Postgres on `5432`).

### 2. Backend env
Create `backend/.env` (gitignored). Example:

```env
APP_NAME=PulseAI
APP_ENV=development
LOG_LEVEL=INFO
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173

# Docker pgvector Postgres (PulseAI DB)
DATABASE_URL=postgresql+psycopg://pulseai:pulseai@localhost:5433/pulseai
DB_STATEMENT_TIMEOUT_SECONDS=30

# Local Redis (Docker)
REDIS_URL=redis://localhost:6379/0

# Kafka / Redpanda (local)
EVENT_BROKER=kafka
KAFKA_BOOTSTRAP_SERVERS=localhost:19092
KAFKA_SECURITY_PROTOCOL=PLAINTEXT
KAFKA_SASL_MECHANISM=
KAFKA_SASL_USERNAME=
KAFKA_SASL_PASSWORD=
KAFKA_NOTES_TOPIC=pulseai.notes
KAFKA_DLQ_TOPIC=pulseai.notes.dlq
KAFKA_CONSUMER_GROUP=pulseai-worker

GROQ_API_KEY=
GROQ_MODEL=openai/gpt-oss-20b
MODEL_SERVICE_URL=http://localhost:8001

# RAG foundation (pgvector)
RAG_ENABLED=true
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
EMBEDDING_DIMENSIONS=384

# Agent options
AGENT_LLM_PLANNER=false
AGENT_MAX_TOOL_STEPS=2
AGENT_MEMORY_ENABLED=true
AGENT_MEMORY_TTL_SECONDS=900

# Free-tier demo worker, off in Kubernetes
INPROCESS_WORKER_ENABLED=false
INPROCESS_WORKER_INTERVAL_SECONDS=1.0
```

Use Docker pgvector Postgres for PulseAI (it is PostgreSQL + pgvector in one). You do not need a separate Postgres app for PulseAI.

### 3. Frontend env
Create `frontend/.env`:

```env
VITE_API_URL=http://127.0.0.1:8000
```

### 4. Migrate DB

```powershell
cd backend
.\.venv\Scripts\python -m alembic upgrade head
```

### 5. Run services locally

Backend:
```powershell
cd backend
.\.venv\Scripts\python -m uvicorn app.main:app --reload
```

Worker:
```powershell
cd backend
.\.venv\Scripts\python ..\worker\run.py
```

Model service:
```powershell
cd model-service
.\.venv\Scripts\Activate.ps1
uvicorn main:app --reload --port 8001
```

Frontend:
```powershell
cd frontend
npm run dev
```

## Production (modern best practice)

Use the **same code and same env var names** in every environment. Do **not** create a separate `.env.production` file in the repo.  
Production values are set in the hosting platform’s environment/secret settings.

### How config works
- The app reads environment variables (via `pydantic-settings` in backend, `VITE_*` in frontend).
- Local: `backend/.env` (gitignored) for convenience.
- Production (Render/Vercel/Neon/Aiven/etc.): set env vars/secrets in the platform dashboard.
- `APP_ENV=production` is just a value you set in prod; the app does not auto-switch to a different file.

### Rules
- **Secrets in platform secret managers/env vars** (Render/Vercel/Neon/Aiven/HF dashboard), not in code or README.
- **Different credentials per environment** (local/dev/prod). Never reuse local credentials in prod.
- **Least privilege:** DB user only needed access; Kafka user only needed topic permissions.
- **TLS in production:** use provider TLS URLs (`sslmode=require` for Postgres, `SASL_SSL` for Aiven Kafka, `https://` URLs).
- **Rotate secrets** if leaked.
- **Validate config on startup** (we already load settings centrally in `app/core/config.py`).
- **Health checks** (`/healthz`, `/readyz`) for deploy platforms and uptime monitors.

### What to set on Render (backend API / worker)

**Non-secrets (plain env vars):**
- `APP_ENV=production`
- `APP_NAME=PulseAI`
- `LOG_LEVEL=INFO`
- `DB_STATEMENT_TIMEOUT_SECONDS=30`
- `CORS_ORIGINS=https://your-frontend.vercel.app`
- `EVENT_BROKER=kafka`
- `KAFKA_SECURITY_PROTOCOL=SASL_SSL`
- `KAFKA_SASL_MECHANISM=SCRAM-SHA-256`
- `KAFKA_NOTES_TOPIC=pulseai.notes`
- `KAFKA_DLQ_TOPIC=pulseai.notes.dlq`
- `KAFKA_CONSUMER_GROUP=pulseai-worker`
- `GROQ_MODEL=openai/gpt-oss-20b`
- `MODEL_SERVICE_URL=https://your-model-service-url`
- `RAG_ENABLED=true`
- `EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2`
- `EMBEDDING_DIMENSIONS=384`

**Secrets (Render “Secret” env vars):**
- `DATABASE_URL` (Neon Postgres URL)
- `REDIS_URL` (Redis provider URL/tokenized URL)
- `KAFKA_BOOTSTRAP_SERVERS` (Aiven)
- `KAFKA_SASL_USERNAME`
- `KAFKA_SASL_PASSWORD`
- `GROQ_API_KEY`

### Vercel (frontend)
- `VITE_API_URL=https://your-api.onrender.com` (env var; not a secret)

### Neon (Postgres)
- Create prod DB.
- Enable `pgvector` for RAG.
- Provide `DATABASE_URL` to Render.

### Aiven Kafka
- Create service/topic.
- Use SASL_SSL credentials in Render.

### Hugging Face Spaces (model service)
- Paid PRO/Team/Enterprise workspaces can host Docker Spaces with the trained artifacts.
- Free personal accounts can host Static Spaces only. Docker and Gradio compute Spaces require PRO, Team, or Enterprise. Our FastAPI model service is a Docker compute service, so Hugging Face hosting is paid.
- For a **free demo only**, keep `model-service` local or expose mock `/analyze` and `/embed` endpoints so the rules and hash-vector fallbacks remain active.
- For **production**, deploy `model-service` as a normal paid container with at least 4 GB RAM. Set `MODEL_SERVICE_URL` to its internal URL. It is a required service, not a missing feature.

### Free-tier demo profile

```env
EVENT_BROKER=memory
INPROCESS_WORKER_ENABLED=true
AGENT_LLM_PLANNER=false
RAG_ENABLED=true
```

Use Neon Free for Postgres with `vector`, Upstash Free for Redis, Vercel Hobby for the frontend, one Render free web service for the API, Groq for chat and Whisper, and Brevo for email. There is no free always-on worker and no free managed Kafka in this setup.

### Production profile

Production keeps every component hosted, including `model-service`:

```env
EVENT_BROKER=kafka
INPROCESS_WORKER_ENABLED=false
MODEL_SERVICE_URL=https://model-service.internal
AGENT_LLM_PLANNER=true
```

The worker runs as its own service, the broker is managed or a durable Postgres outbox, and `model-service` runs from `model-service/Dockerfile` with `ml/artifacts/` included. Good hosts are Render paid, Railway, Fly.io, Cloud Run, AWS ECS, or a paid Hugging Face Docker Space.

Do not put the model service on Render free. A second free Render account does not change the limit: every free web service is still 0.1 CPU and 512 MB RAM. Use one paid Render service with at least 4 GB RAM, preferably in the same account as the API so private networking and secrets stay simple.

### UptimeRobot
- Ping `https://your-api.onrender.com/healthz` (or `/readyz` depending on what you want to monitor).

## Why this is "best"

- Local `.env` files are convenient and gitignored.
- Production uses platform-managed env vars/secrets, so secrets are not in source control.
- Same code reads env vars in all environments, so deploys are predictable.
