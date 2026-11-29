"""Gemini embeddings for document chunks and questions."""

import asyncio

from google import genai
from google.genai import types

from app.config import Settings, get_settings
from app.errors import ServiceUnavailableError
from app.services.clients import gemini_client
from app.services.resilience import call_external


class Embedder:
    """Create embeddings with the task prefixes recommended for Gemini Embedding 2."""

    def __init__(self, client: genai.Client | None = None, settings: Settings | None = None) -> None:
        self._client = client
        self._settings = settings or get_settings()

    async def embed_documents(self, items: list[tuple[str, str]]) -> list[list[float]]:
        """Embed ``(title, text)`` pairs, sending batches concurrently."""
        texts = [f"title: {title} | text: {text}" for title, text in items]
        size = self._settings.embedding_batch_size
        limit = asyncio.Semaphore(self._settings.max_concurrency)

        async def run(batch: list[str]) -> list[list[float]]:
            async with limit:
                return await self._embed(batch)

        batches = [texts[i : i + size] for i in range(0, len(texts), size)]
        results = await asyncio.gather(*(run(batch) for batch in batches))
        return [vector for batch in results for vector in batch]

    async def embed_query(self, question: str) -> list[float]:
        """Embed a user question."""
        vectors = await self._embed([f"task: question answering | query: {question}"])
        return vectors[0]

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        """Embed one batch and return one vector per text."""
        client = self._client or gemini_client()
        # Each text needs its own Content, otherwise the model merges them into one vector.
        contents = [types.Content(parts=[types.Part.from_text(text=t)]) for t in texts]
        config = types.EmbedContentConfig(output_dimensionality=self._settings.embedding_dimensions)
        response = await call_external(
            "Embedding service",
            lambda: client.aio.models.embed_content(
                model=self._settings.embedding_model, contents=contents, config=config
            ),
        )
        vectors = [list(item.values) for item in response.embeddings or []]
        if len(vectors) != len(texts):
            raise ServiceUnavailableError("Embedding service returned an unexpected result.")
        return vectors
