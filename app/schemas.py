"""Pydantic models shared across the service."""

from datetime import datetime

from pydantic import BaseModel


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
