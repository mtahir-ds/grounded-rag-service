"""Cached SDK clients. Retries are disabled here and handled by ``resilience``."""

from functools import lru_cache

from google import genai
from google.genai import types
from groq import AsyncGroq
from qdrant_client import AsyncQdrantClient

from app.config import get_settings
from app.errors import ServiceUnavailableError


@lru_cache
def gemini_client() -> genai.Client:
    """Return the shared Gemini client."""
    settings = get_settings()
    key = settings.gemini_api_key.get_secret_value()
    if not key:
        raise ServiceUnavailableError("Gemini is not configured.")
    options = types.HttpOptions(
        timeout=int(settings.request_timeout_seconds * 1000),
        retry_options=types.HttpRetryOptions(attempts=1),
    )
    return genai.Client(api_key=key, http_options=options)


@lru_cache
def groq_client() -> AsyncGroq:
    """Return the shared Groq client."""
    settings = get_settings()
    key = settings.groq_api_key.get_secret_value()
    if not key:
        raise ServiceUnavailableError("Groq is not configured.")
    return AsyncGroq(api_key=key, timeout=settings.request_timeout_seconds, max_retries=0)


@lru_cache
def qdrant_client() -> AsyncQdrantClient:
    """Return the shared Qdrant client."""
    settings = get_settings()
    if not settings.qdrant_url:
        raise ServiceUnavailableError("The vector database is not configured.")
    return AsyncQdrantClient(
        url=settings.qdrant_url,
        api_key=settings.qdrant_api_key.get_secret_value(),
        timeout=int(settings.request_timeout_seconds),
    )
