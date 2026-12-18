from fastapi import APIRouter, File, HTTPException, UploadFile, status

from app.schemas.note import AttachmentExtractResponse
from app.services.attachments import MAX_ATTACHMENT_BYTES, AttachmentError, extract_text

router = APIRouter(prefix="/api/attachments", tags=["attachments"])


@router.post("/extract", response_model=AttachmentExtractResponse)
async def extract_attachment_endpoint(file: UploadFile = File(...)) -> AttachmentExtractResponse:
    """Read an uploaded file and return text the user can review before saving a note."""
    data = await file.read(MAX_ATTACHMENT_BYTES + 1)
    try:
        result = extract_text(file.filename or "attachment", data)
    except AttachmentError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return AttachmentExtractResponse(
        filename=result.filename,
        text=result.text,
        char_count=result.char_count,
        truncated=result.truncated,
        kind=result.kind,
    )
