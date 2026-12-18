from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from langgraph.graph import END, StateGraph
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.services.llm import generate_grounded_answer
from app.services.notes import list_notes
from app.services.rag import search_note_chunks

ToolName = Literal["search_notes", "recent_notes"]
ALLOWED_TOOLS: frozenset[str] = frozenset({"search_notes", "recent_notes"})
_UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)


class AgentPlan(BaseModel):
    """Validated decision produced by the planner node."""

    tool: ToolName
    query: str | None = None
    limit: int = Field(default=3, ge=1, le=5)


class AgentState(TypedDict, total=False):
    request: str
    max_sources: int
    tool_name: str
    tool_args: dict[str, Any]
    context_blocks: list[str]
    sources: list[str]
    tool_error: str | None
    answer: str
    provider: str
    model: str | None


@dataclass(frozen=True)
class AgentResult:
    answer: str
    provider: str
    model: str | None
    tool_used: str
    sources: list[str]


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def build_plan(request: str) -> AgentPlan:
    """Choose one allowlisted tool using deterministic rules.

    This is intentionally explicit and cheap. Swapping in an LLM tool-calling
    planner later does not require changing the tool dispatcher or guardrails.
    """
    q = _clean(request).lower()
    if re.search(r"\b(recent|latest|newest|last)\b", q) and "note" in q:
        return AgentPlan(tool="recent_notes", limit=3)
    follow_up_tokens = ("action item", "action items", "follow up", "todo", "to-do")
    if any(token in q for token in follow_up_tokens):
        return AgentPlan(tool="search_notes", query=_clean(request), limit=4)
    return AgentPlan(tool="search_notes", query=_clean(request), limit=3)


def dispatch_tool(
    db: Session,
    tool_name: str,
    args: dict[str, Any],
) -> tuple[list[str], list[str], str | None]:
    """Run only allowlisted tools and return UI-safe context/snippets."""
    if tool_name not in ALLOWED_TOOLS:
        return [], [], f"Tool '{tool_name}' is not allowed"

    try:
        limit = int(args.get("limit", 3))
        if tool_name == "search_notes":
            query = _clean(str(args.get("query") or ""))
            if not query:
                return [], [], "Search query is required"
            matches = search_note_chunks(db, query, limit=limit)
            snippets = [_clean(match.content) for match in matches]
            return snippets, snippets[:limit], None

        notes = list_notes(db, limit=limit, offset=0)
        blocks: list[str] = []
        for note in notes:
            title = _clean(note.title or "") or "Untitled note"
            analysis = note.analysis
            detail = ""
            if analysis is not None:
                detail = _clean(analysis.summary or "")
                if not detail and analysis.action_items:
                    detail = "; ".join(analysis.action_items[:3])
            if not detail:
                detail = _clean(note.content)
            snippet = f"{title}: {detail}" if detail else title
            blocks.append(snippet[:500])
        return blocks, blocks[:limit], None
    except Exception as exc:  # noqa: BLE001 - a tool failure must not break the request
        return [], [], f"Tool failed: {type(exc).__name__}"


def _fallback_answer(context_blocks: list[str], tool_error: str | None) -> str:
    if tool_error and not context_blocks:
        return "I couldn't look that up safely right now. Please try again."
    if not context_blocks:
        return (
            "I couldn't find relevant notes for that question yet. "
            "Try adding a note or asking with different words."
        )
    top = _clean(context_blocks[0])
    snippet = top if len(top) <= 280 else top[:277].rstrip() + "..."
    return f"Based on your notes, the most relevant point is: {snippet}"


def _answer_node(state: AgentState) -> dict[str, Any]:
    context = list(state.get("context_blocks") or [])
    tool_error = state.get("tool_error")
    if context:
        llm = generate_grounded_answer(
            question=str(state.get("request") or ""),
            context_blocks=context,
        )
        if llm is not None:
            return {"answer": llm.answer, "provider": llm.provider, "model": llm.model}

    return {
        "answer": _fallback_answer(context, tool_error),
        "provider": "retrieval-fallback",
        "model": None,
    }


def _validate_node(state: AgentState) -> dict[str, Any]:
    answer = _UUID_RE.sub("", _clean(str(state.get("answer") or "")))
    if not answer:
        answer = "I couldn't produce an answer from your notes."
    if len(answer) > 2000:
        answer = answer[:1997] + "..."

    max_sources = int(state.get("max_sources", 3))
    sources: list[str] = []
    for raw in list(state.get("sources") or [])[:max_sources]:
        safe = _UUID_RE.sub("", _clean(str(raw)))[:500]
        if safe:
            sources.append(safe)
    return {"answer": answer, "sources": sources}


def build_agent_graph(db: Session):
    """Build a small LangGraph with plan -> tool -> answer -> guardrail nodes."""

    def plan_node(state: AgentState) -> dict[str, Any]:
        plan = build_plan(str(state.get("request") or ""))
        return {
            "tool_name": plan.tool,
            "tool_args": {"query": plan.query, "limit": plan.limit},
        }

    def tool_node(state: AgentState) -> dict[str, Any]:
        blocks, sources, error = dispatch_tool(
            db,
            str(state.get("tool_name") or ""),
            dict(state.get("tool_args") or {}),
        )
        return {"context_blocks": blocks, "sources": sources, "tool_error": error}

    def route_plan(state: AgentState) -> str:
        tool = str(state.get("tool_name") or "")
        return tool if tool in ALLOWED_TOOLS else "answer"

    graph = StateGraph(AgentState)
    graph.add_node("plan", plan_node)
    graph.add_node("tool", tool_node)
    graph.add_node("answer", _answer_node)
    graph.add_node("validate", _validate_node)
    graph.set_entry_point("plan")
    graph.add_conditional_edges(
        "plan",
        route_plan,
        {
            "search_notes": "tool",
            "recent_notes": "tool",
            "answer": "answer",
        },
    )
    graph.add_edge("tool", "answer")
    graph.add_edge("answer", "validate")
    graph.add_edge("validate", END)
    return graph.compile()


def run_agent(db: Session, request: str, *, max_sources: int = 3) -> AgentResult:
    """Run the agent for one request and return a validated, UI-safe result."""
    cleaned = _clean(request)
    state = build_agent_graph(db).invoke(
        {"request": cleaned, "max_sources": max(1, min(max_sources, 5))}
    )
    tool_used = str(state.get("tool_name") or "none")
    if tool_used not in ALLOWED_TOOLS:
        tool_used = "none"
    return AgentResult(
        answer=str(state.get("answer") or ""),
        provider=str(state.get("provider") or "retrieval-fallback"),
        model=state.get("model"),
        tool_used=tool_used,
        sources=list(state.get("sources") or []),
    )
