from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from starlette.concurrency import run_in_threadpool

from app.models.user import User
from app.schemas.note import AttachmentExtractResponse
from app.services.attachments import AttachmentError, extract_text
from app.services.auth import get_current_user

router = APIRouter(prefix="/api/attachments", tags=["attachments"])


@router.post("/extract", response_model=AttachmentExtractResponse)
async def extract_attachment_endpoint(
    file: UploadFile = File(...),
    _current_user: User = Depends(get_current_user),
) -> AttachmentExtractResponse:
    data = await file.read()
    try:
        # PDF/DOCX parsing is CPU-bound; keep the event loop free while it runs.
        result = await run_in_threadpool(extract_text, file.filename or "upload", data)
    except AttachmentError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AttachmentExtractResponse(
        filename=result.filename,
        text=result.text,
        char_count=result.char_count,
        truncated=result.truncated,
        kind=result.kind,
    )
