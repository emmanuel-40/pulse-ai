from pydantic import BaseModel, Field


class AnalyzeRequest(BaseModel):
    note_id: str | None = None
    title: str | None = Field(default=None, max_length=200)
    content: str = Field(min_length=1, max_length=20000)
    source_type: str = Field(default="text")


class AnalyzeResponse(BaseModel):
    summary: str
    action_items: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    category: str = "general"
    model_version: str


class EmbedRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=256)
    model: str | None = None


class EmbedResponse(BaseModel):
    vectors: list[list[float]]
    model: str
    dimensions: int
