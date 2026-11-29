"""Ingestion pipeline: validate, de-duplicate, extract, chunk, embed and store."""

import asyncio
import hashlib
import logging
import uuid
from datetime import UTC, datetime

from app.config import Settings, get_settings
from app.errors import (
    AppError,
    DocumentNotFoundError,
    DuplicateDocumentError,
    FileTooLargeError,
    NoTextError,
)
from app.guardrails import sanitize_file_name, validate_upload
from app.ingestion.chunking import build_chunks
from app.ingestion.extract import OcrFunction, extract_document
from app.schemas import Chunk, DocumentRecord
from app.services.embeddings import Embedder
from app.services.ocr import ocr_page
from app.services.vector_store import VectorStore

logger = logging.getLogger(__name__)


class IngestionService:
    """Add and remove documents."""

    def __init__(
        self,
        store: VectorStore,
        embedder: Embedder,
        ocr: OcrFunction = ocr_page,
        settings: Settings | None = None,
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._ocr = ocr
        self._settings = settings or get_settings()
        self._locks: dict[str, asyncio.Lock] = {}

    async def ingest(self, owner_id: str, file_name: str, data: bytes) -> DocumentRecord:
        """Ingest one file for an owner and return its registry entry."""
        name = sanitize_file_name(file_name)
        file_type = await asyncio.to_thread(validate_upload, name, data, self._settings)
        digest = hashlib.sha256(data).hexdigest()
        # Deterministic id: the same owner and content always map to the same document.
        document_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{owner_id}:{digest}"))

        async with self._locks.setdefault(document_id, asyncio.Lock()):
            await self._store.ensure_collections()
            if await self._store.get_document(owner_id, document_id):
                raise DuplicateDocumentError()

            extraction = await extract_document(data, file_type, self._settings, self._ocr)
            chunks = build_chunks(
                extraction.segments,
                document_id=document_id,
                owner_id=owner_id,
                file_name=name,
                settings=self._settings,
            )
            if not chunks:
                raise NoTextError()
            if len(chunks) > self._settings.max_chunks_per_document:
                raise FileTooLargeError("The document contains too much text to process.")

            vectors = await self._embedder.embed_documents(
                [(self._title(chunk), chunk.text) for chunk in chunks]
            )
            record = DocumentRecord(
                document_id=document_id,
                owner_id=owner_id,
                file_name=name,
                file_type=file_type,
                sha256=digest,
                size_bytes=len(data),
                page_count=extraction.page_count,
                chunk_count=len(chunks),
                flagged_chunks=sum(chunk.suspicious for chunk in chunks),
                created_at=datetime.now(UTC),
            )
            await self._persist(record, chunks, vectors)
        logger.info("Ingested document %s with %d chunks", document_id, len(chunks))
        return record

    async def list_documents(self, owner_id: str) -> list[DocumentRecord]:
        """Return the owner's documents."""
        await self._store.ensure_collections()
        return await self._store.list_documents(owner_id)

    async def delete(self, owner_id: str, document_id: str) -> None:
        """Delete a document's vectors first, then its registry entry."""
        await self._store.ensure_collections()
        if not await self._store.get_document(owner_id, document_id):
            raise DocumentNotFoundError()
        await self._store.delete_chunks(owner_id, document_id)
        await self._store.delete_document(document_id)
        logger.info("Deleted document %s", document_id)

    async def _persist(
        self, record: DocumentRecord, chunks: list[Chunk], vectors: list[list[float]]
    ) -> None:
        """Store everything, removing partial data if a write fails."""
        try:
            await self._store.upsert_chunks(chunks, vectors)
            await self._store.save_document(record)
        except AppError:
            try:
                await self._store.delete_chunks(record.owner_id, record.document_id)
            except AppError:
                logger.error("Cleanup failed for document %s", record.document_id)
            raise

    @staticmethod
    def _title(chunk: Chunk) -> str:
        return f"{chunk.file_name} - {chunk.section}" if chunk.section else chunk.file_name
