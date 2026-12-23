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

# Auth: short-lived JWT access cookie + rotating refresh cookie
JWT_SECRET_KEY=change-me-in-env
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=15
REFRESH_TOKEN_EXPIRE_DAYS=30
AUTH_COOKIE_NAME=pulseai_access
REFRESH_COOKIE_NAME=pulseai_refresh
TOKEN_XOR_KEY=change-me-xor-key
COOKIE_SECURE=false
COOKIE_SAMESITE=lax
COOKIE_DOMAIN=
FRONTEND_URL=http://localhost:5173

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
- Production (Render/Vercel/Neon/managed Kafka/etc.): set env vars/secrets in the platform dashboard.
- `APP_ENV=production` is just a value you set in prod; the app does not auto-switch to a different file.

### Rules
- **Secrets in platform secret managers/env vars** (Render/Vercel/Neon/HF dashboard), not in code or README.
- **Different credentials per environment** (local/dev/prod). Never reuse local credentials in prod.
- **Least privilege:** DB user only needed access; Kafka user only needed topic permissions.
- **TLS in production:** use provider TLS URLs (`sslmode=require` for Postgres, `SASL_SSL` for managed Kafka, `https://` URLs).
- **Rotate secrets** if leaked.
- **Validate config on startup** (we already load settings centrally in `app/core/config.py`).
- **Health checks** (`/healthz`, `/readyz`) for deploy platforms and uptime monitors.
- **Auth cookies:** login, verification, and refresh set two HttpOnly cookies. `pulseai_access` is a short-lived signed JWT (15 min default) checked on every protected request. `pulseai_refresh` is an opaque random token whose SHA-256 hash is stored in Postgres `refresh_tokens`; `/api/auth/refresh` rotates it on use, and replaying a rotated token revokes that session family. Logout revokes the current refresh token; password reset revokes all refresh tokens for the user. Set `COOKIE_SECURE=true` and `COOKIE_SAMESITE=none` when frontend and API are on different domains, and make sure `CORS_ORIGINS` includes the frontend origin.
- **Daily caps:** the backend enforces per-user and global daily limits (notes, Groq chat across Ask + Assistant, Whisper transcriptions, reindex jobs, and Brevo email codes) plus per-IP/per-email auth rate limits, including `/api/auth/refresh`. See `backend/.env.example` for defaults.

### What to set on Render (backend API / worker)

**Non-secrets (plain env vars):**
- `APP_ENV=production`
- `APP_NAME=PulseAI`
- `LOG_LEVEL=INFO`
- `DB_STATEMENT_TIMEOUT_SECONDS=30`
- `CORS_ORIGINS=https://your-frontend.vercel.app`
- `FRONTEND_URL=https://your-frontend.vercel.app`
- `JWT_ALGORITHM=HS256`
- `ACCESS_TOKEN_EXPIRE_MINUTES=15`
- `REFRESH_TOKEN_EXPIRE_DAYS=30`
- `AUTH_COOKIE_NAME=pulseai_access`
- `REFRESH_COOKIE_NAME=pulseai_refresh`
- `COOKIE_SECURE=true`
- `COOKIE_SAMESITE=none`
- `DAILY_AI_LIMIT=15`
- `DAILY_AI_GLOBAL_LIMIT=90`
- `DAILY_TRANSCRIBE_LIMIT=15`
- `DAILY_TRANSCRIBE_GLOBAL_LIMIT=90`
- `DAILY_EMAIL_LIMIT=3`
- `DAILY_EMAIL_GLOBAL_LIMIT=30`
- `AUTH_REFRESH_LIMIT=60`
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
- `JWT_SECRET_KEY` (long random value, different from local)
- `TOKEN_XOR_KEY` (another long random value)
- `KAFKA_BOOTSTRAP_SERVERS` (managed Kafka provider)
- `KAFKA_SASL_USERNAME`
- `KAFKA_SASL_PASSWORD`
- `GROQ_API_KEY`
- `BREVO_API_KEY`

### Vercel (frontend)
- `VITE_API_URL=https://your-api.onrender.com` (env var; not a secret)

### Neon (Postgres)
- Create prod DB.
- Enable `pgvector` for RAG.
- Provide `DATABASE_URL` to Render.

### Managed Kafka (production)
- Aiven's free Kafka tier is discontinued. Use a paid managed Kafka service or a durable Postgres outbox worker instead.
- Create the `pulseai.notes` and `pulseai.notes.dlq` topics.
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
