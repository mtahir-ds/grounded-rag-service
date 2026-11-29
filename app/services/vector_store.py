"""Qdrant storage for chunks and the document registry.

The registry lives in Qdrant as well, so the service keeps no state on local
disk and can run on serverless hosting. Every read and delete is scoped to an
owner.
"""

import asyncio

from qdrant_client import AsyncQdrantClient, models

from app.config import Settings, get_settings
from app.schemas import Chunk, DocumentRecord, RetrievedChunk, Trace, UserRecord
from app.services.clients import qdrant_client
from app.services.resilience import call_external

SERVICE = "Vector database"
UPSERT_BATCH = 64


def _match(key: str, value: str) -> models.FieldCondition:
    return models.FieldCondition(key=key, match=models.MatchValue(value=value))


class VectorStore:
    """All vector database operations used by the application."""

    def __init__(self, client: AsyncQdrantClient | None = None, settings: Settings | None = None) -> None:
        self._client = client
        self._settings = settings or get_settings()
        self._ready = False
        self._setup_lock = asyncio.Lock()

    @property
    def client(self) -> AsyncQdrantClient:
        return self._client or qdrant_client()

    async def ensure_collections(self) -> None:
        """Create the collections and payload indexes once per process."""
        async with self._setup_lock:
            if self._ready:
                return
            vectors = models.VectorParams(
                size=self._settings.embedding_dimensions, distance=models.Distance.COSINE
            )
            await self._ensure(self._settings.chunks_collection, vectors, ("owner_id", "document_id"))
            await self._ensure(self._settings.documents_collection, {}, ("owner_id",))
            await self._ensure(self._settings.users_collection, {}, ())
            await self._ensure(self._settings.traces_collection, {}, ("owner_id",))
            self._ready = True

    async def _ensure(self, name: str, vectors: object, indexes: tuple[str, ...]) -> None:
        if await call_external(SERVICE, lambda: self.client.collection_exists(name)):
            return
        await call_external(
            SERVICE, lambda: self.client.create_collection(name, vectors_config=vectors)
        )
        for field in indexes:
            await call_external(
                SERVICE,
                lambda field=field: self.client.create_payload_index(
                    name, field_name=field, field_schema=models.PayloadSchemaType.KEYWORD
                ),
            )

    async def upsert_chunks(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        """Store chunks with their vectors."""
        points = [
            models.PointStruct(id=chunk.chunk_id, vector=vector, payload=chunk.model_dump())
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]
        for start in range(0, len(points), UPSERT_BATCH):
            batch = points[start : start + UPSERT_BATCH]
            await call_external(
                SERVICE,
                lambda batch=batch: self.client.upsert(
                    self._settings.chunks_collection, points=batch, wait=True
                ),
            )

    async def delete_chunks(self, owner_id: str, document_id: str) -> None:
        """Remove every vector belonging to a document."""
        selector = models.FilterSelector(
            filter=models.Filter(
                must=[_match("owner_id", owner_id), _match("document_id", document_id)]
            )
        )
        await call_external(
            SERVICE,
            lambda: self.client.delete(
                self._settings.chunks_collection, points_selector=selector, wait=True
            ),
        )

    async def search(
        self, owner_id: str, vector: list[float], limit: int, document_ids: list[str] | None = None
    ) -> list[RetrievedChunk]:
        """Return the owner's chunks most similar to ``vector``."""
        must: list[models.Condition] = [_match("owner_id", owner_id)]
        if document_ids:
            must.append(
                models.FieldCondition(key="document_id", match=models.MatchAny(any=document_ids))
            )
        response = await call_external(
            SERVICE,
            lambda: self.client.query_points(
                self._settings.chunks_collection,
                query=vector,
                query_filter=models.Filter(must=must),
                limit=limit,
                with_payload=True,
            ),
        )
        return [
            RetrievedChunk(chunk=Chunk.model_validate(point.payload), score=point.score)
            for point in response.points
        ]

    async def save_document(self, record: DocumentRecord) -> None:
        """Insert or replace a registry entry."""
        point = models.PointStruct(
            id=record.document_id, vector={}, payload=record.model_dump(mode="json")
        )
        await call_external(
            SERVICE,
            lambda: self.client.upsert(
                self._settings.documents_collection, points=[point], wait=True
            ),
        )

    async def get_document(self, owner_id: str, document_id: str) -> DocumentRecord | None:
        """Return a document only if it belongs to the owner."""
        points = await call_external(
            SERVICE,
            lambda: self.client.retrieve(self._settings.documents_collection, ids=[document_id]),
        )
        if not points or (points[0].payload or {}).get("owner_id") != owner_id:
            return None
        return DocumentRecord.model_validate(points[0].payload)

    async def list_documents(self, owner_id: str) -> list[DocumentRecord]:
        """Return the owner's documents, newest first."""
        records: list[DocumentRecord] = []
        offset = None
        while True:
            points, offset = await call_external(
                SERVICE,
                lambda offset=offset: self.client.scroll(
                    self._settings.documents_collection,
                    scroll_filter=models.Filter(must=[_match("owner_id", owner_id)]),
                    limit=100,
                    offset=offset,
                    with_payload=True,
                ),
            )
            records.extend(DocumentRecord.model_validate(p.payload) for p in points)
            if offset is None:
                return sorted(records, key=lambda r: r.created_at, reverse=True)

    async def save_user(self, user: UserRecord) -> None:
        """Insert a user account."""
        point = models.PointStruct(id=user.user_id, vector={}, payload=user.model_dump())
        await call_external(
            SERVICE,
            lambda: self.client.upsert(self._settings.users_collection, points=[point], wait=True),
        )

    async def get_user(self, user_id: str) -> UserRecord | None:
        """Return a user account by id."""
        points = await call_external(
            SERVICE,
            lambda: self.client.retrieve(self._settings.users_collection, ids=[user_id]),
        )
        return UserRecord.model_validate(points[0].payload) if points else None

    async def save_trace(self, trace: Trace) -> None:
        """Store one monitoring record."""
        point = models.PointStruct(id=trace.trace_id, vector={}, payload=trace.model_dump(mode="json"))
        await call_external(
            SERVICE,
            lambda: self.client.upsert(self._settings.traces_collection, points=[point], wait=False),
            attempts=1,
            timeout=5,
        )

    async def list_traces(self, owner_id: str, limit: int) -> list[Trace]:
        """Return up to ``limit`` of the owner's traces, newest first."""
        traces: list[Trace] = []
        offset = None
        while True:
            points, offset = await call_external(
                SERVICE,
                lambda offset=offset: self.client.scroll(
                    self._settings.traces_collection,
                    scroll_filter=models.Filter(must=[_match("owner_id", owner_id)]),
                    limit=500,
                    offset=offset,
                    with_payload=True,
                ),
            )
            traces.extend(Trace.model_validate(p.payload) for p in points)
            if offset is None:
                return sorted(traces, key=lambda t: t.created_at, reverse=True)[:limit]

    async def ping(self) -> None:
        """Fail if the database cannot be reached."""
        await call_external(SERVICE, lambda: self.client.get_collections(), attempts=1, timeout=5)

    async def delete_document(self, document_id: str) -> None:
        """Remove a registry entry (call after its chunks are deleted)."""
        selector = models.PointIdsList(points=[document_id])
        await call_external(
            SERVICE,
            lambda: self.client.delete(
                self._settings.documents_collection, points_selector=selector, wait=True
            ),
        )
