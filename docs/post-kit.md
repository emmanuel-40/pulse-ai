# PulseAI — post kit

Use this to write the follow-up post. Everything here reflects what is actually in the repo right now.

## 1. What was achieved since the last post

You said the next items were **RAG, AI agent, evals**. Here is the honest status:

| Item | Status | What it means |
|---|---|---|
| pgvector RAG | **Done** | Notes chunked deterministically, embedded with `all-MiniLM-L6-v2` (384 dims), stored in Postgres/pgvector with an HNSW cosine index. `/api/rag/search` + `/api/rag/ask`. Lexical fallback if embeddings fail. |
| Grounded Q&A | **Done** | Groq answers only from retrieved note text when `GROQ_API_KEY` is set; otherwise a safe retrieval-excerpt fallback. Never invents facts. |
| LangGraph agent | **Done** | `plan → tool → answer → guardrail`. Allowlisted tools only: `search_notes` and `recent_notes`. Pydantic-validated output, IDs stripped, safe fallback on failure. |
| Async reindex | **Done** | `/api/rag/reindex` returns `202`; a DB-backed job is claimed atomically by the worker with bounded retries + jitter. |
| Resilience | **Done** | Timeouts on all external calls, bounded retries for transient failures only, transactional outbox, dedupe via `processed_events`, atomic `pending → processing` claim, DLQ for poison events. |
| File attachments | **Done** | `POST /api/attachments/extract`: TXT / MD / CSV / JSON / log / PDF / DOCX, max 5 MB. Text is prefilled into an editable note; no raw file is stored. |
| UI refresh | **Done** | Dark glass theme, drag-and-drop upload, paged "All notes" library with Load more, 220-char note truncation with expand, two ask modes (Find in notes / Assistant), adaptive 1s polling while a note is processing. |
| Performance | **Done** | Embedder cached per process, worker poll 250 ms, T5 skipped for notes under 25 words. Note saved → READY in about half a second in the browser. |
| Tests | **Done** | 39 backend tests passing, ruff clean, frontend build passing. |
| **Evals** | **Not done** | No evaluation harness/metrics yet. Say "next" — do not claim it. |
| Voice notes | **Not done** | On the roadmap, not built. |
| CI / deploy / K8s | **Not done** | On the roadmap, not built. |

## 2. Code / package structure

```
pulseai/
├── backend/
│   ├── app/
│   │   ├── api/          notes, rag, agent, attachments, health
│   │   ├── core/         config, errors
│   │   ├── db/           session, health
│   │   ├── models/       Note, NoteAnalysis, NoteChunk, Outbox,
│   │   │                 ProcessedEvent, RagJob, IdempotencyKey
│   │   ├── schemas/      Pydantic request/response models
│   │   └── services/     broker, cache, outbox, processing, rag,
│   │                     rag_jobs, embeddings, llm, agent, attachments,
│   │                     notes, model_client, resilience
│   ├── alembic/versions/ 5 migrations (notes, events, analysis,
│   │                     note_chunks + HNSW, rag_jobs)
│   └── tests/            9 test files, 39 tests
├── worker/               run.py — outbox publisher + Kafka consumer
├── model-service/        /analyze — fine-tuned T5 + DistilBERT with rules fallback
├── ml/
│   ├── data/             labeled datasets + builders
│   └── training/         TF-IDF baseline, DistilBERT, T5 fine-tuning
├── frontend/
│   └── src/
│       ├── api/client.ts
│       ├── components/   NoteForm, NoteList, NoteCard,
│       │                 AskNotesPanel, ApiStatus
│       ├── App.tsx, index.css, types.ts
├── docs/                 environment.md, screenshots/dashboard.jpg
├── docker-compose.yml    pgvector Postgres :5433, Redis, Redpanda :19092
└── README.md
```

Stack: FastAPI · SQLAlchemy · Alembic · PostgreSQL + pgvector · Redis · Kafka/Redpanda · LangGraph · Hugging Face · Groq · React + TypeScript + Tailwind + TanStack Query + Zod.

## 3. X thread draft

**Post 1 — hook**

> I kept building my AI note assistant after my last update.
>
> Promised: RAG, an agent, evals.
>
> Shipped: pgvector RAG, a LangGraph agent that picks its own tools, file uploads, and a dashboard that turns a note into a summary + action items in about half a second.
>
> Here's what's real and what's still coming 🧵

**Post 2 — RAG**

> RAG is live, not mocked.
>
> Notes are chunked, embedded with all-MiniLM-L6-v2 (384 dims), stored in pgvector with an HNSW cosine index. `/api/rag/search` + `/api/rag/ask`.
>
> Groq answers only from retrieved notes when a key is set. No key → safe retrieval excerpts. It never makes things up.

**Post 3 — agent**

> The Assistant isn't a prompt trick. It's a LangGraph graph:
>
> plan → tool → answer → guardrail
>
> Allowed tools: search_notes, recent_notes. Nothing else. Output is Pydantic-validated, IDs stripped, and it falls back safely if a tool misbehaves.

**Post 4 — reliability**

> The boring part I'm proud of:
>
> transactional outbox → Kafka → worker with dedupe, atomic claim, bounded retries + jitter, and a DLQ. Even the RAG reindex is a DB-backed job with retries, not a blocking request.
>
> It behaves like a system, not a demo.

**Post 5 — attachments + UI**

> You can now drop a TXT / MD / PDF / DOCX / CSV / JSON note instead of typing it. Text is prefilled and editable — the file itself isn't stored.
>
> New UI: paged library, expandable notes, two ask modes, and adaptive polling — 1s while a note is processing, idle when done.

**Post 6 — honest close**

> Still on the list: evaluation metrics, voice transcription, CI, deployment, K8s demo.
>
> I'm not claiming evals yet — that's the next milestone.
>
> 39 tests passing, ruff clean, frontend build green. Built locally, verified end to end.
>
> [screenshot + repo structure below]

## 4. Screenshot

`docs/screenshots/dashboard.jpg` — full workspace view: hero ("Notes that become useful on their own"), capture form, Ask your notes panel, and Recent notes. Ready to attach.
