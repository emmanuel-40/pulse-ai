import re

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.note import AgentRunRequest, AgentRunResponse
from app.services.agent import run_agent
from app.services.auth import get_current_user
from app.services.cache import Cache, get_cache
from app.services.limits import DailyLimitExceeded, enforce_usage_limit, raise_limit_http
from app.services.notes import count_notes

router = APIRouter(prefix="/api/agent", tags=["agent"])


def _is_count_question(question: str) -> bool:
    q = question.strip().lower()
    return bool(
        re.search(r"\b(how many|number of|count)\b.*\bnotes?\b", q)
        or re.search(r"\bnotes?\b.*\b(count|how many)\b", q)
    )


@router.post("/run", response_model=AgentRunResponse)
def run_agent_endpoint(
    payload: AgentRunRequest,
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
    current_user: User = Depends(get_current_user),
) -> AgentRunResponse:
    question = payload.request.strip()
    if _is_count_question(question):
        total = count_notes(db, owner_id=current_user.id)
        label = "note" if total == 1 else "notes"
        return AgentRunResponse(
            request=question,
            answer=f"You have {total} {label} saved.",
            provider="notes-count",
            model=None,
            tool_used="count_notes",
            tools_used=["count_notes"],
            sources=[],
        )

    try:
        enforce_usage_limit(
            cache,
            action="AI answers",
            user_limit=settings.daily_ai_limit,
            global_limit=settings.daily_ai_global_limit,
            user_id=current_user.id,
        )
    except DailyLimitExceeded as exc:
        raise_limit_http(exc)

    result = run_agent(
        db,
        question,
        owner_id=current_user.id,
        max_sources=payload.max_sources,
        cache=cache,
    )
    return AgentRunResponse(
        request=payload.request,
        answer=result.answer,
        provider=result.provider,
        model=result.model,
        tool_used=result.tool_used,
        tools_used=result.tools_used,
        sources=result.sources,
    )
