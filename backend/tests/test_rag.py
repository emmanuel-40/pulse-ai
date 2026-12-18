from app.core.config import settings
from app.schemas.note import NoteCreate
from app.services.embeddings import HashEmbedder
from app.services.notes import create_note
from app.services.rag import search_note_chunks
from app.services.rag_jobs import enqueue_reindex, process_pending_reindex


def _use_hash_embedder(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.rag.get_embedder",
        lambda **kwargs: HashEmbedder(dimensions=kwargs.get("dimensions", 384)),
    )


def test_create_note_builds_chunks_when_rag_enabled(db_session, cache, monkeypatch) -> None:
    monkeypatch.setattr(settings, "rag_enabled", True)
    _use_hash_embedder(monkeypatch)
    note = create_note(
        db_session,
        NoteCreate(title="Plan", content="Meeting with team. Action: send report tomorrow. Follow up next week.", source_type="text"),
        "idem-rag-0001",
        cache,
    )

    matches = search_note_chunks(db_session, "send report", limit=5, note_id=note.id)
    assert matches
    assert any("send report" in m.content.lower() for m in matches)


def test_search_chunks_returns_empty_for_blank_query(db_session) -> None:
    assert search_note_chunks(db_session, "   ", limit=5) == []


def test_rag_search_endpoint(client, db_session, cache, monkeypatch) -> None:
    monkeypatch.setattr(settings, "rag_enabled", True)
    _use_hash_embedder(monkeypatch)
    note = create_note(
        db_session,
        NoteCreate(title="Roadmap", content="Launch checklist. Prepare demo. Ship MVP next week.", source_type="text"),
        "idem-rag-0002",
        cache,
    )
    db_session.commit()

    res = client.get("/api/rag/search", params={"q": "launch checklist", "limit": 3})
    assert res.status_code == 200
    body = res.json()
    assert body["query"] == "launch checklist"
    assert len(body["results"]) >= 1
    assert body["results"][0]["note_id"] == str(note.id)


def test_rag_ask_endpoint_falls_back_without_llm(client, db_session, cache, monkeypatch) -> None:
    monkeypatch.setattr(settings, "rag_enabled", True)
    monkeypatch.setattr(settings, "groq_api_key", "")
    _use_hash_embedder(monkeypatch)
    create_note(
        db_session,
        NoteCreate(title="Standup", content="We discussed deployment. Action: configure Redis and deploy backend.", source_type="text"),
        "idem-rag-0003",
        cache,
    )
    db_session.commit()

    res = client.post("/api/rag/ask", json={"question": "deploy backend", "limit": 3})
    assert res.status_code == 200
    body = res.json()
    assert body["provider"] == "retrieval-fallback"
    assert "deploy" in body["answer"].lower() or "redis" in body["answer"].lower()
    assert len(body["sources"]) >= 1


def test_rag_reindex_endpoint_indexes_existing_notes(client, db_session, cache, monkeypatch) -> None:
    monkeypatch.setattr(settings, "rag_enabled", False)
    _use_hash_embedder(monkeypatch)
    note = create_note(
        db_session,
        NoteCreate(title="Old note", content="Customer asked for invoice reminder and payment follow up.", source_type="text"),
        "idem-rag-0004",
        cache,
    )
    db_session.commit()

    # RAG was off at creation time, so no chunks yet.
    assert search_note_chunks(db_session, "invoice reminder", limit=5, note_id=note.id) == []

    monkeypatch.setattr(settings, "rag_enabled", True)
    res = client.post("/api/rag/reindex", json={"limit": 50})
    assert res.status_code == 202
    queued = res.json()
    assert queued["status"] == "pending"
    assert queued["job_id"]

    processed, results = process_pending_reindex(db_session)
    assert processed == 1
    assert results == ["rag-reindex-completed"]

    status_res = client.get(f"/api/rag/reindex/{queued['job_id']}")
    assert status_res.status_code == 200
    body = status_res.json()
    assert body["status"] == "completed"
    assert body["scanned_notes"] >= 1
    assert body["indexed_notes"] >= 1
    assert body["chunks_written"] >= 1

    matches = search_note_chunks(db_session, "invoice reminder", limit=5, note_id=note.id)
    assert len(matches) >= 1


def test_reindex_job_retries_after_failure(db_session, monkeypatch) -> None:
    job = enqueue_reindex(db_session, limit=10)

    def fail(**_kwargs):
        raise RuntimeError("temporary embedding failure")

    monkeypatch.setattr("app.services.rag_jobs.reindex_note_chunks", fail)

    processed, results = process_pending_reindex(db_session)

    assert processed == 0
    assert results == ["rag-reindex-failed"]
    db_session.refresh(job)
    assert job.status.value == "pending"
    assert job.attempts == 1
    assert job.next_attempt_at > job.requested_at
