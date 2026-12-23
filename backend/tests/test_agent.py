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


def _seed_note(db_session, cache, user, content: str, key: str = "idem-agent-0001") -> None:
    create_note(
        db_session,
        NoteCreate(title="Release plan", content=content, source_type="text"),
        key,
        owner_id=user.id,
        cache=cache,
    )
    db_session.commit()


def test_agent_run_uses_search_tool_with_retrieval_fallback(
    client, db_session, cache, monkeypatch, user
) -> None:
    monkeypatch.setattr(settings, "rag_enabled", True)
    monkeypatch.setattr(settings, "groq_api_key", "")
    _use_hash_embedder(monkeypatch)
    _seed_note(
        db_session,
        cache,
        user,
        "Action: deploy backend and verify the Redis cache. Follow up tomorrow.",
    )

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
    assert body["tools_used"] == ["search_notes"]


def test_agent_tool_allowlist_blocks_unsafe_tool(db_session, monkeypatch, user) -> None:
    monkeypatch.setattr(settings, "groq_api_key", "")
    monkeypatch.setattr(
        "app.services.agent.plan_agent_action",
        lambda **kwargs: {"tool": "delete_notes", "query": "Delete all my notes"},
    )

    result = run_agent(db_session, "find everything in my notes", max_sources=2, owner_id=user.id)
    assert result.tool_used in ALLOWED_TOOLS
    assert set(result.tools_used) <= set(ALLOWED_TOOLS)
    assert "delete_notes" not in result.tools_used
    assert "delete_notes" not in result.answer
    assert ALLOWED_TOOLS == ("search_notes", "recent_notes")


def test_agent_refuses_write_requests_without_claiming_success(db_session, monkeypatch, user) -> None:
    monkeypatch.setattr(settings, "groq_api_key", "test-key")
    monkeypatch.setattr(
        "app.services.agent.generate_grounded_answer",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("LLM should not run for write requests")),
    )

    for request in (
        "delete my note about fame",
        "please remove the voice note",
        "can you update the title of my note?",
    ):
        result = run_agent(db_session, request, owner_id=user.id, max_sources=2)
        assert result.provider == "guardrail"
        assert result.tools_used == []
        lowered = result.answer.lower()
        assert "can't" in lowered or "cannot" in lowered
        assert "deleted" not in lowered
        assert "done" not in lowered


def test_agent_llm_planner_and_memory(db_session, monkeypatch, user) -> None:
    monkeypatch.setattr(settings, "rag_enabled", True)
    monkeypatch.setattr(settings, "groq_api_key", "test-key")
    monkeypatch.setattr(settings, "agent_llm_planner", True)
    monkeypatch.setattr(settings, "agent_memory_enabled", True)
    _use_hash_embedder(monkeypatch)
    _seed_note(db_session, None, user, "Meeting tomorrow at 7am for Java roles.", "idem-agent-planner")

    from app.services.cache import InMemoryCache
    cache = InMemoryCache()

    calls: list[dict] = []

    def fake_plan(**kwargs):
        calls.append(kwargs)
        return {"tool": "recent_notes", "limit": 2, "reason": "list notes"}

    monkeypatch.setattr("app.services.agent.plan_agent_action", fake_plan)
    monkeypatch.setattr(
        "app.services.agent.generate_grounded_answer",
        lambda **kwargs: type("LLMResult", (), {
            "answer": "You saved a 7am Java roles meeting.",
            "provider": "groq",
            "model": "test-model",
        })(),
    )

    first = run_agent(
        db_session, "show my recent notes", owner_id=user.id, max_sources=3, cache=cache
    )
    assert first.tool_used == "recent_notes"
    assert first.provider == "groq"
    assert calls and calls[0]["history"] == []

    second = run_agent(
        db_session, "what time?", owner_id=user.id, max_sources=3, cache=cache
    )
    assert calls[-1]["history"], "second call should include short conversation memory"
    assert calls[-1]["history"][-1]["role"] == "assistant"


def test_recent_notes_phrasings_use_recent_tool(monkeypatch, user) -> None:
    from app.services.agent import _fallback_plan

    for request in ("can you list the last 3 notes", "list last 2 notes", "show my latest notes", "newest notes"):
        plan = _fallback_plan(request, max_sources=3)
        assert plan.tool == "recent_notes", request

    assert _fallback_plan("can you list the last 3 notes", max_sources=3).limit == 3
    assert _fallback_plan("list last 2 notes", max_sources=3).limit == 2
    assert _fallback_plan("show my notes", max_sources=3).limit == 3


def test_followup_search_uses_previous_topic(monkeypatch, user) -> None:
    from app.services.agent import _fallback_plan

    plan = _fallback_plan(
        "what time?",
        max_sources=3,
        history=[
            {"role": "user", "content": "meeting time"},
            {"role": "assistant", "content": "7 am tomorrow"},
        ],
    )
    assert plan.tool == "search_notes"
    assert "meeting time" in (plan.query or "")


def test_agent_retries_with_other_tool_when_first_returns_nothing(
    db_session, monkeypatch, user
) -> None:
    monkeypatch.setattr(settings, "rag_enabled", False)
    monkeypatch.setattr(settings, "groq_api_key", "")
    monkeypatch.setattr(settings, "agent_llm_planner", False)
    monkeypatch.setattr(settings, "agent_max_tool_steps", 2)

    result = run_agent(db_session, "meeting time", owner_id=user.id, max_sources=2)
    assert result.tools_used[-1] == "recent_notes"
    assert len(result.tools_used) == 2
