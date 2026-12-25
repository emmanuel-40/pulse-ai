from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from typing import Any, Literal, TypedDict
from uuid import UUID

from langgraph.graph import END, StateGraph
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.cache import Cache
from app.services.llm import generate_grounded_answer, plan_agent_action
from app.services.note_intent import recent_notes_count
from app.services.notes import list_notes
from app.services.rag import search_note_chunks

ToolName = Literal["search_notes", "recent_notes"]
ALLOWED_TOOLS: tuple[str, ...] = ("search_notes", "recent_notes")
_UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)

RECENT_MARKERS = (
    "show my notes", "list my notes",
    "what have i saved", "everything i saved", "all my notes",
)
# Matches "recent notes", "the last 3 notes", "latest three notes", "newest note", ...
_RECENT_RE = re.compile(
    r"\b(?:recent|latest|last|newest)\s+(?:\d+\s+|one\s+|two\s+|three\s+|four\s+|five\s+|few\s+|couple\s+)?notes?\b",
    re.IGNORECASE,
)


# The agent is read-only. Refuse write requests up front instead of letting the
# answer model claim it deleted or changed something it never touched.
_WRITE_VERB_RE = re.compile(
    r"\b(delete|remove|erase|drop|edit|update|rename|modify|overwrite|create|add|save|write)\b",
    re.IGNORECASE,
)
_WRITE_PREFIX_RE = re.compile(
    r"^\s*(?:(?:please|kindly|hey|hi|ok|okay)\s+)*"
    r"(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?)?"
    r"(?:(?:please)\s+)?",
    re.IGNORECASE,
)


def _write_intent(request: str) -> str | None:
    """Return the requested write verb when the request asks to change data."""
    stripped = _WRITE_PREFIX_RE.sub("", request)
    match = _WRITE_VERB_RE.match(stripped)
    return match.group(1).lower() if match else None


class AgentPlan(BaseModel):
    """Validated decision produced by the planner node."""

    tool: ToolName
    query: str | None = None
    limit: int = Field(default=3, ge=1, le=5)
    reason: str | None = None
    source: Literal["llm", "rules"] = "rules"


class AgentState(TypedDict, total=False):
    request: str
    owner_id: UUID
    max_sources: int
    history: list[dict[str, str]]
    steps: int
    tool_name: str
    tool_args: dict[str, Any]
    tool_names: list[str]
    context_blocks: list[str]
    sources: list[str]
    tool_error: str | None
    needs_more: bool
    answer: str
    provider: str
    model: str | None


@dataclass(frozen=True)
class AgentResult:
    answer: str
    provider: str
    model: str | None
    tool_used: str
    tools_used: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)


def _sanitize_context(text: str) -> str:
    # Guardrail: never leak internal IDs into model context/output.
    return _UUID_RE.sub("[note]", re.sub(r"\s+", " ", text)).strip()


def _fallback_plan(
    request: str,
    *,
    max_sources: int,
    history: list[dict[str, str]] | None = None,
) -> AgentPlan:
    q = request.strip()
    lowered = q.lower()
    count = recent_notes_count(request)
    if count is not None:
        return AgentPlan(tool="recent_notes", limit=count, source="rules")
    if _RECENT_RE.search(lowered) or any(marker in lowered for marker in RECENT_MARKERS):
        return AgentPlan(tool="recent_notes", limit=max_sources, source="rules")

    query = q
    if history and len(q.split()) <= 5:
        # Follow-up like "what time?" should search with the earlier topic,
        # not simply return the newest note.
        previous_next = [
            str(turn.get("content", "")).strip()
            for turn in history
            if turn.get("role") == "user" and str(turn.get("content", "")).strip()
        ]
        if previous_next:
            query = f"{previous_next[-1]} {q}".strip()

    return AgentPlan(tool="search_notes", query=query, limit=max_sources, source="rules")


def _plan_request(
    request: str,
    *,
    max_sources: int,
    history: list[dict[str, str]] | None = None,
) -> AgentPlan:
    proposed = plan_agent_action(request=request, history=history)
    if proposed is not None:
        try:
            candidate = AgentPlan.model_validate(proposed)
            candidate.limit = min(candidate.limit, max_sources)
            candidate.source = "llm"
            candidate.query = (candidate.query or "").strip() or None
            return candidate
        except (ValidationError, ValueError):
            pass
    return _fallback_plan(request, max_sources=max_sources, history=history)


def _tool_search_notes(db: Session, *, owner_id: UUID, query: str, limit: int) -> list[str]:
    matches = search_note_chunks(db, query, owner_id=owner_id, limit=limit)
    return [_sanitize_context(m.content) for m in matches]


def _tool_recent_notes(db: Session, *, owner_id: UUID, limit: int) -> list[str]:
    notes = list_notes(db, limit=limit, offset=0, owner_id=owner_id)
    blocks: list[str] = []
    for note in notes:
        text = note.content
        if note.analysis and note.analysis.summary:
            text = f"{note.analysis.summary} | {text}"
        blocks.append(_sanitize_context(text))
    return blocks


def _memory_key(owner_id: UUID) -> str:
    return f"agent:memory:{owner_id}"


# Serialises the read-modify-write in _save_memory.
_memory_lock = threading.Lock()


def _load_history(cache: Cache | None, owner_id: UUID) -> list[dict[str, str]]:
    if cache is None or not settings.agent_memory_enabled:
        return []
    try:
        import json

        raw = cache.get(_memory_key(owner_id))
        value = json.loads(raw) if raw else []
        if isinstance(value, list):
            return [
                {"role": str(turn.get("role", "user")), "content": str(turn.get("content", ""))[:500]}
                for turn in value[-6:]
                if isinstance(turn, dict)
            ]
    except Exception:  # memory is optional
        return []
    return []


def _save_memory(
    cache: Cache | None,
    owner_id: UUID,
    request: str,
    answer: str,
) -> None:
    """Append the latest exchange to the cached conversation history.

    The read-modify-write runs under `_memory_lock`: two concurrent answers
    would otherwise each read the same history and the second write would drop
    the first one's turns.
    """
    if cache is None or not settings.agent_memory_enabled:
        return
    try:
        import json

        with _memory_lock:
            history = _load_history(cache, owner_id)
            history.extend([
                {"role": "user", "content": request[:500]},
                {"role": "assistant", "content": answer[:500]},
            ])
            cache.set(
                _memory_key(owner_id),
                json.dumps(history[-6:]),
                settings.agent_memory_ttl_seconds,
            )
    except Exception:  # memory is optional
        pass


def build_agent_graph(db: Session):
    def plan_node(state: AgentState) -> AgentState:
        plan = _plan_request(
            state["request"],
            max_sources=state["max_sources"],
            history=state.get("history", []),
        )
        return {
            "steps": 0,
            "context_blocks": [],
            "sources": [],
            "tool_names": [],
            "needs_more": True,
            "tool_name": plan.tool,
            "tool_args": {"query": plan.query, "limit": plan.limit},
        }

    def tool_node(state: AgentState) -> AgentState:
        tool_name = str(state.get("tool_name") or "")
        args = state.get("tool_args", {})
        limit = int(args.get("limit", state["max_sources"]))
        limit = max(1, min(limit, 5))

        if tool_name not in ALLOWED_TOOLS:
            return {
                "context_blocks": [],
                "sources": [],
                "tool_names": list(state.get("tool_names", [])),
                "tool_error": "Requested tool is not allowed.",
                "needs_more": False,
            }

        try:
            if tool_name == "search_notes":
                query = str(args.get("query") or state["request"]).strip()
                blocks = _tool_search_notes(db, owner_id=state["owner_id"], query=query, limit=limit)
                source = f"search_notes:{query[:60]}"
            else:
                blocks = _tool_recent_notes(db, owner_id=state["owner_id"], limit=limit)
                source = "recent_notes"
        except Exception as exc:  # tool failure -> safe fallback
            return {
                "context_blocks": [],
                "sources": [],
                "tool_names": list(state.get("tool_names", [])),
                "tool_error": f"Tool failed: {exc.__class__.__name__}",
                "needs_more": False,
            }

        existing = list(state.get("context_blocks", []))
        seen = {block[:200] for block in existing}
        merged = existing + [block for block in blocks[:limit] if block[:200] not in seen]
        return {
            "context_blocks": merged[: max(state["max_sources"] * 2, limit)],
            "sources": list(state.get("sources", [])) + [source],
            "tool_names": list(state.get("tool_names", [])) + [tool_name],
            "tool_error": None,
            "steps": int(state.get("steps", 0)) + 1,
            "needs_more": not bool(merged),
        }

    def maybe_continue(state: AgentState) -> str:
        if state.get("needs_more") and int(state.get("steps", 0)) < settings.agent_max_tool_steps:
            return "replan"
        return "answer"

    def replan_node(state: AgentState) -> AgentState:
        # Second attempt uses the other tool (deterministic, no extra LLM call).
        previous = state.get("tool_name")
        tool = "recent_notes" if previous == "search_notes" else "search_notes"
        return {
            "tool_name": tool,
            "tool_args": {"query": state["request"], "limit": state["max_sources"]},
        }

    def answer_node(state: AgentState) -> AgentState:
        question = state["request"]
        context_blocks = state.get("context_blocks", [])
        llm = generate_grounded_answer(
            question=question,
            context_blocks=context_blocks,
            history=state.get("history", []),
        )
        if llm is not None:
            return {"answer": llm.answer, "provider": llm.provider, "model": llm.model}

        if not context_blocks:
            return {
                "answer": (
                    "I could not find relevant notes for that request yet. "
                    "Try saving a note first or asking with more specific keywords."
                ),
                "provider": "retrieval-fallback",
                "model": None,
            }

        bullets = "\n".join(f"- {block[:220]}" for block in context_blocks[:3])
        return {
            "answer": f"From your notes (most relevant):\n{bullets}",
            "provider": "retrieval-fallback",
            "model": None,
        }

    def guardrail_node(state: AgentState) -> AgentState:
        answer = str(state.get("answer") or "").strip()
        answer = _UUID_RE.sub("[redacted]", answer)
        if not answer:
            answer = "I could not generate a safe answer from your notes right now."
        return {"answer": answer}

    graph = StateGraph(AgentState)
    graph.add_node("plan", plan_node)
    graph.add_node("tool", tool_node)
    graph.add_node("replan", replan_node)
    graph.add_node("answer", answer_node)
    graph.add_node("guardrail", guardrail_node)
    graph.set_entry_point("plan")
    graph.add_edge("plan", "tool")
    graph.add_conditional_edges("tool", maybe_continue, {"replan": "replan", "answer": "answer"})
    graph.add_edge("replan", "tool")
    graph.add_edge("answer", "guardrail")
    graph.add_edge("guardrail", END)
    return graph.compile()


def run_agent(
    db: Session,
    request: str,
    *,
    owner_id: UUID,
    max_sources: int = 3,
    cache: Cache | None = None,
) -> AgentResult:
    max_sources = max(1, min(max_sources, 5))
    cleaned_request = request.strip()

    verb = _write_intent(cleaned_request)
    if verb is not None:
        if verb in {"delete", "remove", "erase", "drop"}:
            hint = "To delete a note, open your library and use the delete button on that note."
        else:
            hint = "To add or change notes, use the capture form or your library."
        return AgentResult(
            answer=f"I can only read your notes, so I can't {verb} anything. {hint}",
            provider="guardrail",
            model=None,
            tool_used="none",
            tools_used=[],
            sources=[],
        )

    history = _load_history(cache, owner_id)
    graph = build_agent_graph(db)
    result = graph.invoke({
        "request": cleaned_request,
        "owner_id": owner_id,
        "max_sources": max_sources,
        "history": history,
    })

    tool_names = [str(name) for name in (result.get("tool_names") or []) if name in ALLOWED_TOOLS]
    tool_name = tool_names[-1] if tool_names else "unknown"
    answer = str(result.get("answer") or "I could not generate an answer.")
    _save_memory(cache, owner_id, cleaned_request, answer)

    sources = [str(s) for s in (result.get("sources") or [])[:max_sources]]
    return AgentResult(
        answer=answer,
        provider=str(result.get("provider") or "retrieval-fallback"),
        model=result.get("model"),
        tool_used=tool_name,
        tools_used=tool_names,
        sources=sources,
    )
