from app.core.config import settings
from app.schemas.note import NoteCreate
from app.services.agent import ALLOWED_TOOLS, run_agent
from app.services.embeddings import HashEmbedder
from app.services.notes import create_note


def _use_hash_embedder(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.rag.get_embedder",
        lambda **kwargs: HashEmbedder(dimensions=kwargs.get("dimensions", 384)),
    )


def test_agent_run_uses_search_tool_with_retrieval_fallback(
    client, db_session, cache, monkeypatch, user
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
        owner_id=user.id,
        cache=cache,
    )
    db_session.commit()

    # login
    from app.services.auth import create_access_token
    client.cookies.set(settings.auth_cookie_name, create_access_token(user.id))

    res = client.post(
        "/api/agent/run",
        json={"request": "What should I deploy next from my notes?", "max_sources": 3},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["tool_used"] == "search_notes"
    assert body["provider"] == "retrieval-fallback"
    assert "deploy" in body["answer"].lower() or "redis" in body["answer"].lower() or "action" in body["answer"].lower()
    assert len(body["sources"]) >= 1


def test_agent_tool_allowlist_blocks_unsafe_tool(db_session, monkeypatch, user) -> None:
    monkeypatch.setattr(settings, "groq_api_key", "")
    # Directly call graph logic via run_agent path by forcing planner to emit bad tool name.
    monkeypatch.setattr("app.services.agent._plan_with_groq", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.agent._fallback_plan", lambda req: ("delete_notes", "What should I do next?"))

    result = run_agent(db_session, "Delete all my notes", max_sources=2, owner_id=user.id)
    assert result.tool_used == "search_notes"
    assert "delete_notes" not in result.answer
    assert ALLOWED_TOOLS == ("search_notes", "recent_notes")
