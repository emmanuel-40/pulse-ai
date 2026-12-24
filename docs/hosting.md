# Hosting guide

This guide explains where each folder goes in production. Free tier is a demo constraint, not the product design. Every runtime component has a hosted production home.

## Folder responsibilities

| Folder | Hosted? | What to do |
|---|---|---|
| `frontend/` | Yes | Deploy to Vercel as a static Vite build. |
| `backend/` | Yes | Deploy the FastAPI image to Render, Cloud Run, ECS, or Kubernetes. |
| `worker/` | Yes | Run as a separate background service using the backend image. |
| `model-service/` | Yes | Deploy its own Docker image on a paid container host with at least 4 GB RAM. |
| `ml/` | Not as a service | Training and evaluation run locally or in CI. `ml/artifacts/` is copied into the model-service image at build time. |
| `infra/k8s/` | Optional | Use as the reference for a real Kubernetes deployment. The kind cluster is for learning. |

```mermaid
flowchart TD
  CODE["Same code and images"] --> CHOICE{"Deployment style"}
  CHOICE -->|"PaaS, simpler"| P["Vercel frontend + Render services + managed data"]
  CHOICE -->|"Kubernetes"| K["Managed cluster runs frontend, backend, worker, model service"]
  P --> DONE["No local apps needed after deploy"]
  K --> DONE
```

These are two different paths. Use one of them, not both. Kubernetes does not require Vercel or Render. PaaS does not require Kubernetes.

```mermaid
flowchart LR
  FE["frontend/"] --> VERCEL["Vercel"]
  BE["backend/"] --> API["Render web service"]
  W["worker/"] --> WORKER["Render background worker"]
  MS["model-service/"] --> MSHOST["Paid container, 4 GB+ RAM"]
  ML["ml/artifacts/"] -->|baked into image| MSHOST
  K8S["infra/k8s/"] --> CLUSTER["Real cluster, optional"]
```

## 1. Database and cache

### Postgres with pgvector

Use Neon Free for a demo or Neon paid for production.

1. Create a Postgres database.
2. Enable the `vector` extension.
3. Copy the connection string into `DATABASE_URL`.
4. Run migrations once from your machine:

```powershell
cd backend
$env:DATABASE_URL='postgresql+psycopg://USER:PASSWORD@HOST/DB?sslmode=require'
.\.venv\Scripts\python -m alembic upgrade head
```

### Redis

Use Upstash Redis. Copy the URL into `REDIS_URL`. It holds cache entries, rate limits, quotas, email codes, and short agent memory.

## 2. Model service

This is a separate paid service. Do **not** put it on Render free or Hugging Face free.

Recommended on Render:

1. Create a new **Web Service**.
2. Connect the GitHub repository.
3. Set the Dockerfile path to `model-service/Dockerfile`.
4. Use the repository root as the build context.
5. Choose a paid instance with at least 4 GB RAM.
6. Health check path: `/healthz`.
7. No special start command is needed. The Dockerfile listens on the `PORT` supplied by Render.
8. After deploy, note the public URL, for example `https://pulseai-model-service.onrender.com`.

The same image works on Railway, Fly.io, Cloud Run, AWS ECS, or a paid Hugging Face Docker Space.

To build it locally:

```powershell
docker build -f model-service\Dockerfile -t pulseai-model-service:local .
```

The build copies `ml/artifacts/` into the image. If you retrain a model, rebuild this image.

## 3. Backend API

Create another Render **Web Service** using `backend/Dockerfile`.

Set these environment variables:

```env
APP_ENV=production
DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST/DB?sslmode=require
REDIS_URL=rediss://default:TOKEN@HOST:6379
JWT_SECRET_KEY=long-random-secret
ACCESS_TOKEN_EXPIRE_MINUTES=15
REFRESH_TOKEN_EXPIRE_DAYS=30
TOKEN_XOR_KEY=another-random-secret
COOKIE_SECURE=true
COOKIE_SAMESITE=none
CORS_ORIGINS=https://your-frontend.vercel.app
FRONTEND_URL=https://your-frontend.vercel.app
EVENT_BROKER=kafka
KAFKA_BOOTSTRAP_SERVERS=your-broker:9092
KAFKA_SECURITY_PROTOCOL=SASL_SSL
KAFKA_SASL_MECHANISM=SCRAM-SHA-256
KAFKA_SASL_USERNAME=your-user
KAFKA_SASL_PASSWORD=your-password
MODEL_SERVICE_URL=https://pulseai-model-service.onrender.com
GROQ_API_KEY=your-key
GROQ_MODEL=openai/gpt-oss-20b
BREVO_API_KEY=your-key
BREVO_SENDER_EMAIL=you@yourdomain.com
RAG_ENABLED=true
AGENT_LLM_PLANNER=true
INPROCESS_WORKER_ENABLED=false
```

Health check path: `/healthz`.

For a paid-only queue setup, use a managed Kafka service or a durable Postgres outbox worker. For a cheap demo, use `EVENT_BROKER=memory` and `INPROCESS_WORKER_ENABLED=true` and skip the separate worker.

## 4. Worker

On Render, create a **Background Worker** using the same `backend/Dockerfile` image.

Override the start command:

```powershell
python worker/run.py
```

Give it the same `DATABASE_URL`, `REDIS_URL`, Kafka, and `MODEL_SERVICE_URL` values as the backend. It claims outbox events, calls the model service, and writes analysis and embeddings back to Postgres.

## 5. Frontend

Deploy `frontend/` to Vercel:

- Framework: Vite
- Build command: `npm run build`
- Output directory: `dist`
- Environment variable: `VITE_API_URL=https://your-api.onrender.com`

Set `CORS_ORIGINS` on the backend to the Vercel URL.

## 6. Free demo variant

If you want to spend nothing:

- Vercel Hobby frontend
- One Render free web service for the API
- Neon Free Postgres
- Upstash Free Redis
- Groq free tier
- Brevo free tier
- `EVENT_BROKER=memory`
- `INPROCESS_WORKER_ENABLED=true`
- Model service running locally or mocked endpoints

This is demo-only. The trained model service is not removed, it is just not hosted on free infrastructure.

Exact env checklist for the free demo:

**Vercel (frontend):**
- `VITE_API_URL=https://your-api.onrender.com`

**Neon Free (Postgres):** create DB, enable `vector`, copy URL to `DATABASE_URL`, then run `alembic upgrade head` once.

**Upstash Free (Redis):** copy the `rediss://...` URL to `REDIS_URL`.

**Render free web service (API, `backend/Dockerfile`), plain env vars:**
```env
APP_ENV=production
APP_NAME=PulseAI
LOG_LEVEL=INFO
CORS_ORIGINS=https://your-frontend.vercel.app
FRONTEND_URL=https://your-frontend.vercel.app
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=15
REFRESH_TOKEN_EXPIRE_DAYS=30
AUTH_COOKIE_NAME=pulseai_access
REFRESH_COOKIE_NAME=pulseai_refresh
COOKIE_SECURE=true
COOKIE_SAMESITE=none
COOKIE_DOMAIN=
GROQ_MODEL=openai/gpt-oss-20b
GROQ_WHISPER_MODEL=whisper-large-v3-turbo
RAG_ENABLED=true
AGENT_LLM_PLANNER=false
EVENT_BROKER=memory
INPROCESS_WORKER_ENABLED=true
DAILY_NOTE_LIMIT=30
DAILY_NOTE_GLOBAL_LIMIT=500
DAILY_AI_LIMIT=15
DAILY_AI_GLOBAL_LIMIT=90
DAILY_TRANSCRIBE_LIMIT=15
DAILY_TRANSCRIBE_GLOBAL_LIMIT=90
DAILY_REINDEX_LIMIT=5
DAILY_REINDEX_GLOBAL_LIMIT=30
DAILY_EMAIL_LIMIT=3
DAILY_EMAIL_GLOBAL_LIMIT=30
AUTH_REFRESH_LIMIT=60
```
**Render secret env vars:** `DATABASE_URL`, `REDIS_URL`, `JWT_SECRET_KEY`, `TOKEN_XOR_KEY`, `GROQ_API_KEY`, `BREVO_API_KEY`, `BREVO_SENDER_EMAIL`.

No Kafka, no separate worker, and no hosted model service on this free profile. Keep `MODEL_SERVICE_URL` unset so the rules/hash fallbacks stay active. Cross-site cookies require `COOKIE_SECURE=true` and `COOKIE_SAMESITE=none` (Render and Vercel are both HTTPS).

### Keep the free demo alive with UptimeRobot

Live demo URLs:
- Frontend (Vercel): `https://pulseai-site.vercel.app`
- Backend (Render): `https://pulse-ai-3c4l.onrender.com`

Create one free monitor in [UptimeRobot](https://uptimerobot.com/):

| Setting | Value |
|---|---|
| Monitor type | HTTP(S) (free plan uses HEAD; GET also works) |
| URL | `https://pulse-ai-3c4l.onrender.com/healthz` |
| Monitoring interval | 5 minutes (free plan default) |
| Timeout | 30 seconds (checks run from North America) |
| Alert contact | Your email |

Both `HEAD` and `GET` return `200` on `/healthz`, so a Keyword monitor (GET) with keyword `"status":"ok"` works too.

What this does:
- **Render free web service:** a request every 5 minutes stays inside the 15-minute inactivity window, so the API does not spin down and visitors avoid the ~50 second cold start.
- **Upstash free Redis:** `/healthz` sends a best-effort `PING` to Redis on every check. That counts as real database activity, so the free database does not get archived after 30 idle days. Upstash sends warning emails before archiving, and keeps a restorable backup.
- **Neon Free Postgres:** `/healthz` deliberately does **not** query Postgres. Neon's compute may suspend after inactivity, which is fine: your data stays intact and the next real request wakes it automatically. Pinging Postgres every 5 minutes would consume Neon's 100 CU-hours/month allowance.
- **Vercel frontend:** static CDN hosting has no spin-down, so it needs no keep-alive ping. Optionally add a second HTTP(s) monitor for `https://pulseai-site.vercel.app` just for alerts.

UptimeRobot's free plan includes 50 monitors at a 5-minute interval. One monitor sends about 288 requests/day, well inside Upstash's free command allowance and Render's free bandwidth.

## 7. Managed Kubernetes options

`kind` is a local learning cluster. It is not a production host. To deploy the same manifests in the cloud, use a managed Kubernetes service.

```mermaid
flowchart TD
  K["Existing kind manifests"] --> C{"Choose a cloud"}
  C -->|"Google Cloud"| G["GKE Autopilot or Standard"]
  C -->|"Azure"| A["AKS Free or Standard tier"]
  C -->|"AWS"| E["EKS"]
  C -->|"Small provider"| D["DigitalOcean, Civo, Linode"]

  G --> P["Production overlay"]
  A --> P
  E --> P
  D --> P

  P --> R["Push images to a registry"]
  P --> I["Add Ingress, DNS, TLS"]
  P --> S["Use cloud secrets"]
  P --> V["Use managed Postgres, Redis, Kafka"]
  P --> M["Model service node with 4 GB+ RAM"]
```

| Platform | Good for | Cost note |
|---|---|---|
| GKE Autopilot | Easiest production Kubernetes, Google Cloud | One Autopilot or zonal cluster gets a monthly free-tier credit. Nodes and traffic still cost. |
| GKE Standard | More control over nodes | One zonal cluster gets the free-tier credit. You manage node pools. |
| AKS Free tier | Cheap experimentation on Azure | Control plane is free in the Free tier, nodes and resources still cost. No production SLA. |
| AKS Standard | Production Azure workloads | Paid control plane with SLA, plus nodes. |
| EKS | Production AWS workloads | Control plane is paid, about $0.10 per hour, plus nodes and networking. |
| DigitalOcean, Civo, Linode | Simpler and often cheaper clusters | Usually no free cluster, but simpler pricing than the big clouds. |

My recommendation for this project: **GKE Autopilot** if you want the least operations work, or **DigitalOcean Kubernetes** if you want simpler pricing. Use AKS or EKS if you already have Azure or AWS credits.

What changes from kind to production:

```text
kind load docker-image              becomes  docker push to GHCR, ECR, GAR, ACR, or Docker Hub
NodePort 30080                      becomes  Ingress + cert-manager + real domain
local secret.yaml                   becomes  cloud secret manager or External Secrets
local Postgres StatefulSet          becomes  managed Postgres with pgvector, or a tuned StatefulSet
local PVC StorageClass              becomes  cloud block storage class
local Kafka / Redpanda              becomes  managed Kafka or a durable outbox worker
port-forward                        becomes  LoadBalancer or Ingress
```

The workload manifests themselves stay mostly the same. Create a production overlay under `infra/k8s/overlays/production/` and patch image names, ingress, storage class, replicas, and resource limits. Keep the existing base manifests as the learning reference.

Official pricing references: [GKE free tier](https://cloud.google.com/kubernetes-engine/pricing), [AKS tiers](https://learn.microsoft.com/en-us/azure/aks/free-standard-pricing-tiers), [EKS pricing](https://aws.amazon.com/eks/pricing).

## 8. Verify production

```text
GET https://your-api.onrender.com/healthz
GET https://your-api.onrender.com/readyz
GET https://your-model-service.onrender.com/healthz
```

Then register, verify the email code, save a note, wait for Ready, and ask a question. If `MODEL_SERVICE_URL` is wrong, analysis still falls back to rules but the trained path is not active.
