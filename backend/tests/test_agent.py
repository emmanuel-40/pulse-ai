from app.core.config import settings
from app.schemas.note import NoteCreate
from app.services.agent import (
    ALLOWED_TOOLS,
    build_plan,
    dispatch_tool,
    run_agent,
)
from app.services.embeddings import HashEmbedder
from app.services.notes import create_note


def _use_hash_embedder(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.rag.get_embedder",
        lambda **kwargs: HashEmbedder(dimensions=kwargs.get("dimensions", 384)),
    )


def test_build_plan_stays_on_allowlist() -> None:
    assert build_plan("show my recent notes").tool == "recent_notes"
    assert build_plan("what are my action items?").tool == "search_notes"
    for request in ("summarize this", "deploy checklist", "follow up tomorrow"):
        assert build_plan(request).tool in ALLOWED_TOOLS


def test_dispatch_tool_rejects_unknown_tool(db_session) -> None:
    blocks, sources, error = dispatch_tool(db_session, "drop_tables", {})
    assert blocks == []
    assert sources == []
    assert error is not None and "not allowed" in error


def test_agent_run_uses_search_tool_with_retrieval_fallback(
    client, db_session, cache, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "rag_enabled", True)
    monkeypatch.setattr(settings, "groq_api_key", "")
    _use_hash_embedder(monkeypatch)
    create_note(
        db_session,
        NoteCreate(
            title="Release plan",
            content="Action: deploy backend and verify the Redis cache. Follow up tomorrow.",
            source_type="text",
        ),
        "idem-agent-0001",
        cache,
    )
    db_session.commit()

    res = client.post(
        "/api/agent/run",
        json={"request": "What action items did I note?", "max_sources": 2},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["tool_used"] == "search_notes"
    assert body["provider"] == "retrieval-fallback"
    assert "deploy" in body["answer"].lower() or "redis" in body["answer"].lower()
    assert 1 <= len(body["sources"]) <= 2


def test_agent_run_uses_recent_notes_tool(client, db_session, cache, monkeypatch) -> None:
    monkeypatch.setattr(settings, "rag_enabled", True)
    monkeypatch.setattr(settings, "groq_api_key", "")
    _use_hash_embedder(monkeypatch)
    create_note(
        db_session,
        NoteCreate(
            title="Planning sync",
            content="Budget review is scheduled for Friday.",
            source_type="text",
        ),
        "idem-agent-0002",
        cache,
    )
    db_session.commit()

    result = run_agent(db_session, "show my recent notes", max_sources=3)
    assert result.tool_used == "recent_notes"
    assert result.provider == "retrieval-fallback"
    assert any("Planning sync" in source for source in result.sources)
    assert "Planning sync" in result.answer


def test_agent_endpoint_rejects_too_many_sources(client) -> None:
    res = client.post(
        "/api/agent/run",
        json={"request": "hello", "max_sources": 99},
    )
    assert res.status_code == 422
