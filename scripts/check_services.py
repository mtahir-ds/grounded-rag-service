"""Verify API keys and configured model names without printing any secret.

Usage: python -m scripts.check_services
"""

from collections.abc import Callable

from google import genai
from google.genai import types
from groq import Groq
from qdrant_client import QdrantClient

from app.config import Settings, get_settings


def gemini_client(settings: Settings) -> genai.Client:
    """Create a Gemini client from the configured key."""
    return genai.Client(api_key=settings.gemini_api_key.get_secret_value())


def check_embedding(settings: Settings) -> str:
    """Request one test embedding."""
    client = gemini_client(settings)  # keep a reference so it is not closed early
    result = client.models.embed_content(
        model=settings.embedding_model,
        contents="connection test",
        config=types.EmbedContentConfig(output_dimensionality=settings.embedding_dimensions),
    )
    return f"vector size {len(result.embeddings[0].values)}"


def check_llm(settings: Settings) -> str:
    """Request one short answer from the primary LLM."""
    client = gemini_client(settings)
    reply = client.models.generate_content(
        model=settings.llm_model, contents="Reply with OK"
    )
    return f"{settings.llm_model} replied {reply.text!r}"


def check_groq(settings: Settings) -> str:
    """List the models available to the Groq key."""
    client = Groq(api_key=settings.groq_api_key.get_secret_value())
    return ", ".join(sorted(m.id for m in client.models.list().data))


def check_qdrant(settings: Settings) -> str:
    """Connect to the cluster and count its collections."""
    client = QdrantClient(
        url=settings.qdrant_url, api_key=settings.qdrant_api_key.get_secret_value()
    )
    return f"connected, {len(client.get_collections().collections)} collection(s)"


def main() -> None:
    """Run every check and report each result independently."""
    settings = get_settings()
    checks: dict[str, Callable[[Settings], str]] = {
        "Gemini embeddings": check_embedding,
        "Gemini LLM": check_llm,
        "Groq": check_groq,
        "Qdrant": check_qdrant,
    }
    for name, check in checks.items():
        try:
            print(f"[OK]   {name}: {check(settings)}")
        except Exception as error:  # report every failure, then continue
            print(f"[FAIL] {name}: {type(error).__name__}: {str(error)[:300]}")


if __name__ == "__main__":
    main()
