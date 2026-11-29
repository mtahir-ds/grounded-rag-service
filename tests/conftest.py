"""Shared fixtures: an in-memory vector database and an offline embedder."""

import hashlib
import io
import re

import pymupdf
import pytest
from docx import Document
from qdrant_client import AsyncQdrantClient

from app.config import Settings
from app.ingestion.upload import IngestionService
from app.services.vector_store import VectorStore


class FakeEmbedder:
    """Deterministic bag-of-words vectors, so tests need no network or keys."""

    def __init__(self, dimensions: int) -> None:
        self.dimensions = dimensions

    def _vector(self, text: str) -> list[float]:
        vector = [0.001] * self.dimensions
        for word in re.findall(r"\w+", text.lower()):
            vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % self.dimensions] += 1.0
        return vector

    async def embed_documents(self, items: list[tuple[str, str]]) -> list[list[float]]:
        return [self._vector(text) for _, text in items]

    async def embed_query(self, question: str) -> list[float]:
        return self._vector(question)


async def fake_ocr(png: bytes) -> str:
    return "Scanned notice: the office closes at 6 pm on Fridays."


def make_pdf(*pages: str) -> bytes:
    """Build a small text PDF; an empty string produces a blank page."""
    with pymupdf.open() as document:
        for text in pages:
            page = document.new_page()
            if text:
                page.insert_textbox(pymupdf.Rect(50, 50, 550, 780), text)
        return document.tobytes()


def make_docx(heading: str, body: str) -> bytes:
    document = Document()
    document.add_heading(heading, level=1)
    document.add_paragraph(body)
    table = document.add_table(rows=2, cols=2)
    for row, values in zip(table.rows, (("Grade", "Leave days"), ("Senior", "28"))):
        for cell, value in zip(row.cells, values):
            cell.text = value
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, embedding_dimensions=64)


@pytest.fixture
async def store(settings):
    client = AsyncQdrantClient(location=":memory:")
    yield VectorStore(client, settings)
    await client.close()


@pytest.fixture
def embedder(settings) -> FakeEmbedder:
    return FakeEmbedder(settings.embedding_dimensions)


@pytest.fixture
def ingestion(store, embedder, settings) -> IngestionService:
    return IngestionService(store, embedder, ocr=fake_ocr, settings=settings)
