"""Pydantic models shared across the service."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import get_settings


class Chunk(BaseModel):
    """A passage of a document together with its source metadata."""

    chunk_id: str
    document_id: str
    owner_id: str
    file_name: str
    page: int | None = None  # PDF page or PPTX slide number
    section: str | None = None  # heading the passage belongs to
    position: int  # order of the chunk within the document
    text: str
    suspicious: bool = False  # contains instruction-like text


class DocumentRecord(BaseModel):
    """Registry entry describing an ingested document."""

    document_id: str
    owner_id: str
    file_name: str
    file_type: str
    sha256: str
    size_bytes: int
    page_count: int | None = None
    chunk_count: int
    flagged_chunks: int = 0
    created_at: datetime


class RetrievedChunk(BaseModel):
    """A chunk returned by vector search with its similarity score."""

    chunk: Chunk
    score: float


class UserRecord(BaseModel):
    """Stored account. Only the password hash is kept."""

    user_id: str
    username: str
    password_hash: str


# ---------------------------------------------------------------- API models


class Credentials(BaseModel):
    """Signup and login body."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"username": "demo_user", "password": "S3cure-pass!"}]}
    )

    username: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=72)

    @field_validator("password")
    @classmethod
    def fits_bcrypt(cls, value: str) -> str:
        if len(value.encode()) > 72:
            raise ValueError("Password must be at most 72 bytes.")
        return value


class UserResponse(BaseModel):
    user_id: str
    username: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class DocumentView(BaseModel):
    """Document details returned to its owner."""

    document_id: str
    file_name: str
    file_type: str
    size_bytes: int
    page_count: int | None = None
    chunk_count: int
    flagged_chunks: int = 0
    created_at: datetime


class DocumentList(BaseModel):
    count: int
    documents: list[DocumentView]


class AskRequest(BaseModel):
    """A question about the caller's documents."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"question": "How many days of annual leave do I get?"}]}
    )

    question: str = Field(max_length=get_settings().max_question_chars)
    document_ids: list[str] | None = Field(default=None, max_length=50)
    top_k: int | None = Field(default=None, ge=1, le=10)

    @field_validator("question")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Question must not be empty.")
        return value


class SourceView(BaseModel):
    """A retrieved chunk as shown to the user."""

    marker: int  # number used by citations such as [1]
    chunk_id: str
    document_id: str
    file_name: str
    page: int | None = None
    section: str | None = None
    position: int
    text: str
    score: float
    cited: bool = False


class WebSource(BaseModel):
    """A web search result, kept apart from the document sources."""

    marker: int  # number used by web citations such as [W1]
    title: str
    url: str
    snippet: str
    cited: bool = False


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0


class AskResponse(BaseModel):
    """Answer, citations and the evidence that was retrieved."""

    answer: str
    answered: bool
    status: str  # answered | not_found | off_topic | refused | no_documents | blocked_output
    citations: list[SourceView]
    chunk_count: int
    retrieved_chunks: list[SourceView]
    answer_source: str = "none"  # documents | web | documents_and_web | none
    web_searched: bool = False  # the model chose to call the web search tool
    web_sources: list[WebSource] = []
    warnings: list[str] = []
    model: str | None = None
    usage: Usage = Usage()
    timings_ms: dict[str, int] = {}


class Trace(BaseModel):
    """One traced question. The question text itself is never stored."""

    trace_id: str
    request_id: str
    owner_id: str
    created_at: datetime
    status: str  # answer status or error code
    http_status: int
    model: str | None = None
    latency_ms: int
    timings_ms: dict[str, int] = {}
    chunk_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class TraceView(BaseModel):
    request_id: str
    created_at: datetime
    status: str
    http_status: int
    model: str | None = None
    latency_ms: int
    timings_ms: dict[str, int] = {}
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class MetricsResponse(BaseModel):
    """Aggregated monitoring figures for the caller's questions."""

    requests: int
    answered: int
    blocked: int
    errors: int
    error_rate: float
    latency_p50_ms: int
    latency_p95_ms: int
    step_p50_ms: dict[str, int]
    input_tokens: int
    output_tokens: int
    total_cost_usd: float
    cost_per_question_usd: float
    recent: list[TraceView]


class ErrorDetail(BaseModel):
    code: str
    message: str
    request_id: str


class ErrorResponse(BaseModel):
    """Shape of every error returned by the API."""

    error: ErrorDetail
