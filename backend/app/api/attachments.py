from fastapi import APIRouter, Depends, File, UploadFile

from app.models.user import User
from app.schemas.note import AttachmentExtractResponse
from app.services.attachments import extract_attachment_text
from app.services.auth import get_current_user

router = APIRouter(prefix="/api/attachments", tags=["attachments"])


@router.post("/extract", response_model=AttachmentExtractResponse)
async def extract_attachment_endpoint(
    file: UploadFile = File(...),
    _current_user: User = Depends(get_current_user),
) -> AttachmentExtractResponse:
    result = await extract_attachment_text(file)
    return AttachmentExtractResponse(
        filename=result.filename,
        text=result.text,
        char_count=result.char_count,
        truncated=result.truncated,
        kind=result.kind,
    )
