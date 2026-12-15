from pydantic import BaseModel, ConfigDict, Field

from app.models.note import NoteStatus


class NoteCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    content: str = Field(min_length=1, max_length=20000)
    source_type: str = Field(default="text", pattern="^(text|audio)$")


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
