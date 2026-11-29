"""Query embedding, vector search, thresholding and optional hybrid fusion."""

import math
import re
from collections import Counter

from app.config import Settings, get_settings
from app.errors import DocumentNotFoundError
from app.schemas import RetrievedChunk
from app.services.embeddings import Embedder
from app.services.vector_store import VectorStore

RRF_K = 60  # standard reciprocal rank fusion constant


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def bm25_scores(query: str, texts: list[str], k1: float = 1.5, b: float = 0.75) -> list[float]:
    """Score ``texts`` against ``query`` with BM25 computed over the candidates."""
    documents = [Counter(_tokens(text)) for text in texts]
    lengths = [sum(counts.values()) for counts in documents]
    average = sum(lengths) / len(lengths) if lengths else 0.0
    scores = [0.0] * len(texts)
    for term in set(_tokens(query)):
        containing = sum(term in counts for counts in documents)
        if not containing:
            continue
        idf = math.log(1 + (len(texts) - containing + 0.5) / (containing + 0.5))
        for index, counts in enumerate(documents):
            frequency = counts[term]
            if frequency:
                norm = k1 * (1 - b + b * lengths[index] / average)
                scores[index] += idf * frequency * (k1 + 1) / (frequency + norm)
    return scores


def fuse(query: str, candidates: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Re-order dense results with reciprocal rank fusion of dense and BM25 ranks."""
    keyword = bm25_scores(query, [c.chunk.text for c in candidates])
    keyword_order = sorted(
        (i for i in range(len(candidates)) if keyword[i] > 0), key=lambda i: -keyword[i]
    )
    fused = [1 / (RRF_K + rank) for rank in range(1, len(candidates) + 1)]
    for rank, index in enumerate(keyword_order, start=1):
        fused[index] += 1 / (RRF_K + rank)
    order = sorted(range(len(candidates)), key=lambda i: -fused[i])
    return [candidates[i] for i in order]


class Retriever:
    """Find the passages most relevant to a question."""

    def __init__(
        self, store: VectorStore, embedder: Embedder, settings: Settings | None = None
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._settings = settings or get_settings()

    async def has_documents(self, owner_id: str) -> bool:
        """Tell whether the owner has uploaded anything."""
        return bool(await self._store.list_documents(owner_id))

    async def retrieve(
        self,
        owner_id: str,
        question: str,
        top_k: int | None = None,
        document_ids: list[str] | None = None,
    ) -> list[RetrievedChunk]:
        """Return up to ``top_k`` chunks above the similarity threshold.

        Raises:
            DocumentNotFoundError: a requested document does not exist (or was deleted).
        """
        await self._store.ensure_collections()
        if document_ids:
            known = {d.document_id for d in await self._store.list_documents(owner_id)}
            if not set(document_ids) <= known:
                raise DocumentNotFoundError()
        limit = top_k or self._settings.top_k
        hybrid = self._settings.retrieval_mode == "hybrid"
        vector = await self._embedder.embed_query(question)
        results = await self._store.search(
            owner_id,
            vector,
            max(limit, self._settings.hybrid_candidates) if hybrid else limit,
            document_ids,
        )
        results = [r for r in results if r.score >= self._settings.score_threshold]
        if hybrid:
            results = fuse(question, results)
        return results[:limit]
