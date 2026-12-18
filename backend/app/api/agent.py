from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.note import AgentRunRequest, AgentRunResponse
from app.services.agent import run_agent

router = APIRouter(prefix="/api/agent", tags=["agent"])


@router.post("/run", response_model=AgentRunResponse)
def run_agent_endpoint(
    payload: AgentRunRequest,
    db: Session = Depends(get_db),
) -> AgentRunResponse:
    result = run_agent(db, payload.request, max_sources=payload.max_sources)
    return AgentRunResponse(
        request=payload.request.strip(),
        answer=result.answer,
        provider=result.provider,
        model=result.model,
        tool_used=result.tool_used,
        sources=result.sources,
    )
