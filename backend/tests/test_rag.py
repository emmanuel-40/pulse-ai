from app.core.config import settings
from app.schemas.note import NoteCreate
from app.services.auth import create_access_token
from app.services.embeddings import HashEmbedder
from app.services.notes import create_note
from app.services.rag import search_note_chunks
from app.services.rag_jobs import enqueue_reindex, process_pending_reindex


def _login(client, user):
    client.cookies.set(settings.auth_cookie_name, create_access_token(user.id))


def _use_hash_embedder(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.rag.get_embedder",
        lambda **kwargs: HashEmbedder(dimensions=kwargs.get("dimensions", 384)),
    )


def test_create_note_builds_chunks_when_rag_enabled(db_session, cache, monkeypatch, user) -> None:
    monkeypatch.setattr(settings, "rag_enabled", True)
    _use_hash_embedder(monkeypatch)
    note = create_note(
        db_session,
        NoteCreate(title="Plan", content="Meeting with team. Action: send report tomorrow. Follow up next week.", source_type="text"),
        "idem-rag-0001",
        owner_id=user.id,
        cache=cache,
    )

    matches = search_note_chunks(db_session, "send report", owner_id=user.id, limit=5, note_id=note.id)
    assert matches
    assert any("send report" in m.content.lower() for m in matches)


def test_search_chunks_returns_empty_for_blank_query(db_session, user) -> None:
    assert search_note_chunks(db_session, "   ", owner_id=user.id, limit=5) == []


def test_search_combines_semantic_and_lexical_matches(db_session, monkeypatch, user) -> None:
    monkeypatch.setattr(settings, "rag_enabled", True)
    _use_hash_embedder(monkeypatch)
    from app.models.note import Note

    indexed = Note(owner_id=user.id, title="Old", content="Quarterly revenue report was published.", source_type="text")
    unindexed = Note(owner_id=user.id, title="New", content="Tomorrow we have a meeting by 7am for Java roles.", source_type="text")
    db_session.add_all([indexed, unindexed])
    db_session.flush()
    from app.models.note_chunk import NoteChunk
    from uuid import uuid4

    db_session.add(NoteChunk(id=uuid4(), note_id=indexed.id, chunk_index=0, content=indexed.content, embedding=[0.1] * 384))
    db_session.add(NoteChunk(id=uuid4(), note_id=unindexed.id, chunk_index=0, content=unindexed.content, embedding=None))
    db_session.commit()

    matches = search_note_chunks(db_session, "meeting time", owner_id=user.id, limit=5)
    assert matches
    assert any(m.note_id == unindexed.id for m in matches), "keyword match on unwindexed note must be returned"


def test_rag_search_endpoint(client, db_session, cache, monkeypatch, user) -> None:
    monkeypatch.setattr(settings, "rag_enabled", True)
    _use_hash_embedder(monkeypatch)
    _login(client, user)
    note = create_note(
        db_session,
        NoteCreate(title="Roadmap", content="Launch checklist. Prepare demo. Ship MVP next week.", source_type="text"),
        "idem-rag-0002",
        owner_id=user.id,
        cache=cache,
    )
    db_session.commit()

    res = client.post("/api/rag/search", json={"query": "launch checklist", "limit": 3})
    assert res.status_code == 200
    body = res.json()
    assert body["query"] == "launch checklist"
    assert len(body["results"]) >= 1
    assert body["results"][0]["note_id"] == str(note.id)


def test_rag_ask_endpoint_falls_back_without_llm(client, db_session, cache, monkeypatch, user) -> None:
    monkeypatch.setattr(settings, "rag_enabled", True)
    monkeypatch.setattr(settings, "groq_api_key", "")
    _use_hash_embedder(monkeypatch)
    _login(client, user)
    create_note(
        db_session,
        NoteCreate(title="Standup", content="We discussed deployment. Action: configure Redis and deploy backend.", source_type="text"),
        "idem-rag-0003",
        owner_id=user.id,
        cache=cache,
    )
    db_session.commit()

    res = client.post("/api/rag/ask", json={"question": "deploy backend", "limit": 3})
    assert res.status_code == 200
    body = res.json()
    assert body["provider"] == "retrieval-fallback"
    assert "deploy" in body["answer"].lower() or "redis" in body["answer"].lower()
    assert len(body["sources"]) >= 1


def test_ask_recent_notes_lists_newest_first(db_session, cache, monkeypatch, user) -> None:
    from datetime import datetime, timedelta, timezone

    from app.services.rag import answer_question

    monkeypatch.setattr(settings, "rag_enabled", False)
    base = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    for index, title in enumerate(("Oldest note", "Middle note", "Newest note")):
        note = create_note(
            db_session,
            NoteCreate(title=title, content=f"Content for {title.lower()}.", source_type="text"),
            f"idem-rag-recent-{index}",
            owner_id=user.id,
            cache=cache,
        )
        # Pin distinct timestamps so fast clocks cannot tie on created_at.
        note.created_at = base + timedelta(minutes=index)
    db_session.commit()

    result = answer_question(db_session, "list recent notes", owner_id=user.id)
    assert result.provider == "recent-notes"
    assert result.matches == []
    newest = result.answer.index("Newest note")
    middle = result.answer.index("Middle note")
    oldest = result.answer.index("Oldest note")
    assert newest < middle < oldest


def test_rag_reindex_endpoint_indexes_existing_notes(client, db_session, cache, monkeypatch, user) -> None:
    # Simulate an older note created before chunk indexing existed.
    monkeypatch.setattr(settings, "rag_enabled", False)
    _use_hash_embedder(monkeypatch)
    _login(client, user)
    from app.models.note import Note
    from app.services.outbox import enqueue_note_created
    note = Note(owner_id=user.id, title="Old note", content="Customer asked for invoice reminder and payment follow up.", source_type="text")
    db_session.add(note)
    db_session.flush()
    enqueue_note_created(db_session, note)
    db_session.commit()
    db_session.refresh(note)

    # No chunks were created for this legacy note.
    assert search_note_chunks(db_session, "invoice reminder", owner_id=user.id, limit=5, note_id=note.id) == []

    monkeypatch.setattr(settings, "rag_enabled", True)
    res = client.post("/api/rag/reindex", json={"limit": 50, "force": True})
    assert res.status_code == 202
    queued = res.json()
    assert queued["status"] == "pending"
    assert queued["job_id"]

    processed, results = process_pending_reindex(db_session)
    assert processed == 1
    assert results[0]["status"] == "completed"

    status_res = client.get(f"/api/rag/reindex/{queued['job_id']}")
    assert status_res.status_code == 200
    body = status_res.json()
    assert body["status"] == "completed"
    assert body["scanned_notes"] >= 1
    assert body["indexed_notes"] >= 1
    assert body["chunks_written"] >= 1

    matches = search_note_chunks(db_session, "invoice reminder", owner_id=user.id, limit=5, note_id=note.id)
    assert len(matches) >= 1


def test_reindex_job_retries_after_failure(db_session, monkeypatch, user) -> None:
    job = enqueue_reindex(db_session, owner_id=user.id, limit=10)

    def fail(**_kwargs):
        raise RuntimeError("temporary embedding failure")

    monkeypatch.setattr("app.services.rag_jobs.reindex_note_chunks", fail)

    processed, results = process_pending_reindex(db_session)

    assert processed == 1
    assert results[0]["status"] == "retry_scheduled"
    db_session.refresh(job)
    assert job.status.value == "pending"
    assert job.attempts == 1
    assert job.next_attempt_at > job.requested_at
