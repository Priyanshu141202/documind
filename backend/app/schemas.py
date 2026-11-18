from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class UserCreate(BaseModel):
    email: str = Field(min_length=5, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=72)  # bcrypt ignores bytes past 72


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    filename: str
    kind: str
    status: str
    stage: str
    progress: int
    error: str | None
    summary: str | None
    page_count: int | None
    created_at: datetime


class AskRequest(BaseModel):
    document_id: int
    question: str = Field(min_length=3, max_length=2000)


class SourceOut(BaseModel):
    n: int
    kind: str
    page: int | None
    section: str | None
    snippet: str
    score: float | None = None


class UsageOut(BaseModel):
    input_tokens: int
    output_tokens: int
    cost_usd: float


class AskResponse(BaseModel):
    answer: str
    route: str
    sources: list[SourceOut]
    usage: UsageOut


class UsageItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    kind: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    created_at: datetime


class UsageSummary(BaseModel):
    requests: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    recent: list[UsageItem]
