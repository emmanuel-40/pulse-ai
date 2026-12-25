from pydantic import BaseModel, ConfigDict, Field

from app.models.note import NoteStatus
from app.models.rag_job import RagJobStatus


class AttachmentExtractResponse(BaseModel):
    filename: str
    text: str
    char_count: int
    truncated: bool
    kind: str


class NoteCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    content: str = Field(min_length=1, max_length=20000)
    source_type: str = Field(default="text", pattern="^(text|audio|file)$")


class TranscribeResponse(BaseModel):
    text: str
    filename: str


class TranscribeJobResponse(BaseModel):
    job_id: str
    status: str
    filename: str


class TranscribeStatusResponse(BaseModel):
    job_id: str
    status: str
    filename: str
    text: str | None = None
    error: str | None = None


class NoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str | None
    source_type: str
    content: str
    status: NoteStatus
    created_at: str
    updated_at: str
    summary: str | None = None
    action_items: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    category: str | None = None


class RagSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=5, ge=1, le=20)


class RagChunkOut(BaseModel):
    note_id: str
    chunk_index: int
    content: str
    score: float


class RagSearchResponse(BaseModel):
    query: str
    results: list[RagChunkOut]


class RagAskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=5, ge=1, le=20)


class RagAskResponse(BaseModel):
    question: str
    answer: str
    provider: str
    model: str | None = None
    sources: list[RagChunkOut]


class RagReindexRequest(BaseModel):
    limit: int = Field(default=200, ge=1, le=1000)
    force: bool = False


class RagReindexResponse(BaseModel):
    job_id: str
    status: RagJobStatus
    scanned_notes: int
    indexed_notes: int
    chunks_written: int
    rag_enabled: bool


class AgentRunRequest(BaseModel):
    request: str = Field(min_length=1, max_length=1000)
    max_sources: int = Field(default=3, ge=1, le=5)


class AgentRunResponse(BaseModel):
    request: str
    answer: str
    provider: str
    model: str | None = None
    tool_used: str
    tools_used: list[str] = []
    sources: list[str]
