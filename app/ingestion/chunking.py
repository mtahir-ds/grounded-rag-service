"""Split extracted segments into overlapping chunks with metadata."""

import uuid

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.config import Settings
from app.guardrails import looks_like_injection
from app.ingestion.extract import Segment
from app.schemas import Chunk

SEPARATORS = ["\n\n", "\n", ". ", "? ", "! ", "۔ ", " ", ""]  # includes the Urdu full stop
MIN_CHUNK_CHARS = 25


def build_chunks(
    segments: list[Segment], *, document_id: str, owner_id: str, file_name: str, settings: Settings
) -> list[Chunk]:
    """Chunk each segment separately so page and section boundaries are kept."""
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=settings.chunk_size_tokens * settings.chars_per_token,
        chunk_overlap=settings.chunk_overlap_tokens * settings.chars_per_token,
        separators=SEPARATORS,
        keep_separator="end",
    )
    pieces = [(segment, text) for segment in segments for text in splitter.split_text(segment.text)]
    # Drop meaningless fragments, unless the whole document is that short.
    meaningful = [p for p in pieces if len(p[1]) >= MIN_CHUNK_CHARS] or pieces
    return [
        Chunk(
            chunk_id=str(uuid.uuid5(uuid.UUID(document_id), str(position))),
            document_id=document_id,
            owner_id=owner_id,
            file_name=file_name,
            page=segment.page,
            section=segment.section,
            position=position,
            text=text,
            suspicious=looks_like_injection(text),
        )
        for position, (segment, text) in enumerate(meaningful)
    ]
