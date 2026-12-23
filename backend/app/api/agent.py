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

router = APIRouter(prefix="/api/agent", tags=["agent"])


@router.post("/run", response_model=AgentRunResponse)
def run_agent_endpoint(
    payload: AgentRunRequest,
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
    current_user: User = Depends(get_current_user),
) -> AgentRunResponse:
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
        payload.request,
        owner_id=current_user.id,
        max_sources=payload.max_sources,
        cache=cache,
    )
    return AgentRunResponse(
        request=payload.request.strip(),
        answer=result.answer,
        provider=result.provider,
        model=result.model,
        tool_used=result.tool_used,
        tools_used=result.tools_used,
        sources=result.sources,
    )
