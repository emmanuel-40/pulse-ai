from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal, TypedDict
from uuid import UUID

from langgraph.graph import END, StateGraph
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.services.llm import generate_grounded_answer
from app.services.notes import list_notes
from app.services.rag import search_note_chunks

ToolName = Literal["search_notes", "recent_notes"]
ALLOWED_TOOLS: tuple[str, ...] = ("search_notes", "recent_notes")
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
    owner_id: UUID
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


def _sanitize_context(text: str) -> str:
    # Guardrail: never leak internal IDs into model context/output.
    return _UUID_RE.sub("[note]", re.sub(r"\s+", " ", text)).strip()


def _fallback_plan(request: str) -> tuple[str, str | None]:
    q = request.strip()
    lowered = q.lower()
    if any(marker in lowered for marker in ("recent notes", "latest notes", "last notes", "show my notes", "list my notes")):
        return "recent_notes", None
    return "search_notes", q


def _plan_with_groq(*args, **kwargs):
    return None


def _plan_request(request: str, *, max_sources: int) -> AgentPlan:
    _ = _plan_with_groq()  # hook for tests/future LLM planner
    tool, query = _fallback_plan(request)
    if tool not in ALLOWED_TOOLS:
        tool = "search_notes"
    return AgentPlan(tool=tool, query=query, limit=max_sources)  # type: ignore[arg-type]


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


def build_agent_graph(db: Session):
    def plan_node(state: AgentState) -> AgentState:
        plan = _plan_request(state["request"], max_sources=state["max_sources"])
        return {
            "tool_name": plan.tool,
            "tool_args": {"query": plan.query, "limit": plan.limit},
        }

    def tool_node(state: AgentState) -> AgentState:
        tool_name = state.get("tool_name", "")
        args = state.get("tool_args", {})
        limit = int(args.get("limit", state["max_sources"]))
        limit = max(1, min(limit, 5))

        if tool_name not in ALLOWED_TOOLS:
            return {
                "context_blocks": [],
                "sources": [],
                "tool_error": "Requested tool is not allowed.",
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
                "tool_error": f"Tool failed: {exc.__class__.__name__}",
            }

        return {
            "context_blocks": blocks[:limit],
            "sources": [source],
            "tool_error": None,
        }

    def answer_node(state: AgentState) -> AgentState:
        question = state["request"]
        context_blocks = state.get("context_blocks", [])
        llm = generate_grounded_answer(question=question, context_blocks=context_blocks)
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

        bullets = "\n".join(f"- {block[:180]}" for block in context_blocks[:3])
        return {
            "answer": (
                "Based on your notes, here is the most relevant context:\n"
                f"{bullets}\n\n"
                "I can answer more precisely if you ask a narrower question."
            ),
            "provider": "retrieval-fallback",
            "model": None,
        }

    def guardrail_node(state: AgentState) -> AgentState:
        answer = _UUID_RE.sub("[redacted]", state.get("answer", "")).strip()
        if state.get("tool_error"):
            # Keep errors internal; user gets a safe response.
            if not answer:
                answer = "I could not use the note tools right now. Please try again."
        return {"answer": answer}

    graph = StateGraph(AgentState)
    graph.add_node("plan", plan_node)
    graph.add_node("tool", tool_node)
    graph.add_node("answer", answer_node)
    graph.add_node("guardrail", guardrail_node)
    graph.set_entry_point("plan")
    graph.add_edge("plan", "tool")
    graph.add_edge("tool", "answer")
    graph.add_edge("answer", "guardrail")
    graph.add_edge("guardrail", END)
    return graph.compile()


def run_agent(db: Session, request: str, *, owner_id: UUID, max_sources: int = 3) -> AgentResult:
    app = build_agent_graph(db)
    result = app.invoke(
        {
            "request": request.strip(),
            "owner_id": owner_id,
            "max_sources": max(1, min(max_sources, 5)),
        }
    )
    return AgentResult(
        answer=result["answer"],
        provider=result.get("provider", "retrieval-fallback"),
        model=result.get("model"),
        tool_used=result.get("tool_name", "none"),
        sources=result.get("sources", []),
    )
