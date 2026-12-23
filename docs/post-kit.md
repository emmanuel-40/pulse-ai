# PulseAI post kit

Use this for follow-up posts. Everything here reflects the repository as it stands now.

## 1. Capability map

```mermaid
flowchart LR
  IN["Text / file / voice"] --> NOTE["Saved note"]
  NOTE --> WORK["Worker + model service"]
  WORK --> A["Summary, category, actions, keywords"]
  NOTE --> RAG["RAG chunks + embeddings"]
  RAG --> ASK["Grounded Ask"]
  RAG --> AG["Assistant agent"]
  AUTH["JWT cookie + codes"] --> NOTE
  K8S["kind lab"] --> WORK
  FREE["Free-tier profile"] --> NOTE
```

## 2. Honest status

| Item | Status | What it means |
|---|---|---|
| Auth and isolation | Done | Email and password, six-digit Brevo codes, short-lived JWT access cookie + rotating refresh cookie, per-user `owner_id` scoping. |
| Notes and uploads | Done | Typed notes, TXT/MD/CSV/JSON/log/PDF/DOCX extraction, idempotent create, editable text. |
| Voice notes | Done | Groq Whisper transcribes audio, user edits the transcript, only text is saved. No audio stored. |
| Async processing | Done | Transactional outbox, broker abstraction, dedupe, atomic claim, retries, DLQ, stuck-note recovery. |
| Analysis | Done | Fine-tuned category transformer, fine-tuned T5 demo for long notes, extractive rules for short notes, deterministic actions and keywords. |
| RAG | Done | Deterministic chunks, embeddings from model service with hash fallback, pgvector storage, semantic plus lexical search. |
| Ask | Done | Grounded answers from note excerpts only, with safe retrieval fallback when Groq is unavailable. |
| Assistant agent | Done | LangGraph plan, tool, answer, guardrail. Optional LLM planner, allowlisted tools, retry with the other tool, short session memory. |
| Evaluations | Done | Sealed test split, macro F1, ROUGE, leakage checks, saved report and chart. Summarizer is not promoted because it loses on sealed test. |
| Kubernetes lab | Done | Single-node kind cluster with Deployments, Services, ConfigMaps, Secrets, probes, PVC, Job, HPA, rollouts, and Headlamp-friendly manifests. |
| Free-tier map | Done | Documented deployment profile using Vercel, Render, Neon, Upstash, Groq, and Brevo. Model service stays local or mocked. |
| Global shared caps | Next | Per-user daily quotas and auth rate limits are live. Shared cross-user demo caps are still planned. |
| CI hardening | Next | Tests are green, but a scheduled CI pipeline is still on the list. |

## 3. Repository structure

```text
pulseai/
├── backend/
│   ├── app/
│   │   ├── api/          notes, rag, agent, attachments, auth, health
│   │   ├── core/         config
│   │   ├── db/           session, health
│   │   ├── models/       Note, NoteAnalysis, NoteChunk, Outbox,
│   │   │                 ProcessedEvent, RagJob, IdempotencyKey, User
│   │   ├── schemas/      Pydantic request and response models
│   │   └── services/     broker, cache, outbox, processing, rag,
│   │                     rag_jobs, embeddings, llm, agent, attachments,
│   │                     notes, model_client, resilience, limits,
│   │                     rate_limit, free_worker
│   ├── alembic/versions/ database migrations
│   └── tests/            57 backend tests
├── worker/               standalone outbox publisher and broker consumer
├── model-service/        /analyze and /embed with trained artifacts
├── ml/
│   ├── data/             labeled datasets and builders
│   ├── training/         baseline, transformer, summarizer training
│   ├── evaluation/       viewable chart and notes
│   └── artifacts/        saved models and evaluation.json
├── frontend/             React, TypeScript, Vite, Tailwind
├── infra/k8s/            kind manifests, Kustomize, PowerShell scripts
├── docs/                 environment.md, post-kit.md, screenshots
├── docker-compose.yml    pgvector Postgres, Redis, Redpanda
└── README.md             architecture, setup, hosting map
```

Stack: FastAPI, SQLAlchemy, Alembic, PostgreSQL with pgvector, Redis, Kafka or Redpanda, LangGraph, Hugging Face, Groq, React, TypeScript, Tailwind, TanStack Query, Zod, and kind for the local Kubernetes lab.

## 4. X thread drafts

**Post 1, hook**

> I kept building my AI note assistant after my last update.
>
> Promised: RAG, an agent, evaluations.
>
> Shipped: pgvector RAG, a LangGraph assistant, voice notes, trained model serving, evaluations, and a local Kubernetes lab.
>
> Here is what is real and what is next.

**Post 2, RAG**

> RAG is live, not mocked.
>
> Notes are chunked, embedded, stored in pgvector, and searched with semantic plus lexical matching. Answers come only from your saved note excerpts.
>
> No matching note means the assistant says so instead of guessing.

**Post 3, agent**

> The Assistant is a LangGraph graph: plan, tool, answer, guardrail.
>
> Tools are allowlisted: search notes and recent notes. An empty first search retries with the other tool. Short memory helps follow-up questions, but facts still come from saved notes.

**Post 4, reliability**

> The part I am proud of is the boring part.
>
> Transactional outbox, dedupe, atomic claims, bounded retries, a dead letter queue, and recovery for notes stuck after a worker crash.
>
> It behaves like a system, not a demo.

**Post 5, training honesty**

> I split the data first, fit preprocessing on train only, tuned on validation, and evaluated once on a sealed test set.
>
> The category transformer beat the baseline. The summarizer looked better on validation but lost on test, so it stays a demo and the baseline remains the fallback.

**Post 6, deployment**

> The full stack runs in a local kind cluster with services, migrations, autoscaling, metrics, and live rollouts.
>
> I also mapped the free-tier version: Vercel, Render, Neon, Upstash, Groq, and Brevo. The heavy model service stays local because free tiers cannot hold it.

## 5. Screenshot

`docs/screenshots/dashboard.jpg` shows the workspace: capture form, Ask your notes panel, and Recent notes. Attach it to Post 1.
