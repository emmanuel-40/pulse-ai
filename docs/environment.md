## Environment setup

This project uses environment variables. Never commit real secrets.

## Local (your current setup)

Use your existing PostgreSQL app and your existing Redis Docker container.

### 1. Create DB
In your PostgreSQL app create a database:
- name: `pulseai` (you already created this)

### 2. Backend env
Create `backend/.env` (gitignored). Example:

```env
APP_NAME=PulseAI
APP_ENV=development
API_HOST=0.0.0.0
API_PORT=8000
LOG_LEVEL=INFO
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173

DATABASE_URL=postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/pulseai
REDIS_URL=redis://localhost:6379/0

EVENT_BROKER=memory
KAFKA_BOOTSTRAP_SERVERS=localhost:19092
KAFKA_SECURITY_PROTOCOL=PLAINTEXT
KAFKA_SASL_MECHANISM=
KAFKA_SASL_USERNAME=
KAFKA_SASL_PASSWORD=
KAFKA_NOTES_TOPIC=pulseai.notes
KAFKA_DLQ_TOPIC=pulseai.notes.dlq
KAFKA_CONSUMER_GROUP=pulseai-worker

GROQ_API_KEY=
GROQ_MODEL=llama-3.1-8b-instant
MODEL_SERVICE_URL=http://localhost:8001
```

Use your real local Postgres password in `backend/.env` only.

`EVENT_BROKER=memory` runs the full outbox and consumer flow without Kafka. To use local Redpanda or Aiven, set `EVENT_BROKER=kafka` and fill the Kafka values.

### 3. Frontend env
Create `frontend/.env`:

```env
VITE_API_URL=http://127.0.0.1:8000
```

### 4. Check it works

```powershell
cd backend
.\.venv\Scripts\python -c "from sqlalchemy import create_engine,text; from dotenv import load_dotenv; import os; load_dotenv(); e=create_engine(os.environ['DATABASE_URL']); 
with e.connect() as c: c.execute(text('SELECT 1')); print('db ok')"
```

## Production (best practice)

Use the same variable names, but different values per environment. Never put real secrets in git.

### Rules
- **Secrets in platform secret managers/env vars** (Render/Vercel/Neon/Aiven/HF dashboard), not in code or README.
- **Different credentials per environment** (local/dev/prod). Never reuse your local DB password in prod.
- **Least privilege:** DB user should only have access it needs; Kafka user only needed topic permissions.
- **TLS in production:** use provider TLS URLs (`sslmode=require` for Postgres, `SASL_SSL` for Aiven Kafka, `https://` URLs).
- **Rotate secrets** if leaked.
- **Validate config on startup** (we already load settings centrally in `app/core/config.py`).
- **Health checks** (`/healthz`, `/readyz`) for deploy platforms and uptime monitors.

### Where each value goes

#### Vercel (frontend)
- `VITE_API_URL=https://your-api.onrender.com`

#### Render (backend API)
- `APP_ENV=production`
- `DATABASE_URL=` Neon Postgres URL (includes TLS)
- `REDIS_URL=` Upstash/Redis provider URL
- `EVENT_BROKER=kafka`
- `KAFKA_BOOTSTRAP_SERVERS=` Aiven bootstrap server
- `KAFKA_SECURITY_PROTOCOL=SASL_SSL`
- `KAFKA_SASL_MECHANISM=SCRAM-SHA-256`
- `KAFKA_SASL_USERNAME=` Aiven service user
- `KAFKA_SASL_PASSWORD=` Aiven service password
- `KAFKA_NOTES_TOPIC=pulseai.notes`
- `KAFKA_CONSUMER_GROUP=pulseai-worker`
- `GROQ_API_KEY=` Groq key
- `MODEL_SERVICE_URL=` Hugging Face Space URL
- `CORS_ORIGINS=https://your-frontend.vercel.app`

#### Render (worker)
Same DB/Redis/Kafka/Groq/model vars as backend (separate service, same env names).

#### Neon (Postgres)
- Create prod DB.
- Enable `pgvector` when we add RAG.
- Give Render the Neon `DATABASE_URL`.

#### Aiven Kafka
- Create service/topic.
- Use SASL_SSL credentials in Render.

#### Hugging Face Spaces (model service)
- Put model-service secrets in Space **Secrets**.
- Expose only needed endpoints.

#### UptimeRobot
- Ping `https://your-api.onrender.com/healthz` (or `/readyz` depending on what you want to monitor).

## Why this is "best"

- Local `.env` files are convenient and gitignored.
- Production uses platform-managed secrets, so secrets are not in source control.
- Same code reads env vars in all environments, so deploys are predictable.
