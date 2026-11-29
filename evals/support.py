"""Caching, rate-limit handling and the LLM judge used by the evaluation."""

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, TypeVar

from app.config import Settings
from app.errors import RateLimitedError, ServiceUnavailableError
from app.services.clients import groq_client
from app.services.embeddings import Embedder
from app.services.ocr import ocr_page
from app.services.resilience import call_external

T = TypeVar("T")
CACHE_DIR = Path(__file__).parent / ".cache"
PATIENCE = 12  # attempts while waiting for free-tier quota
PAUSE_SECONDS = 20


class Cache:
    """JSON file cache, so an interrupted run resumes without repeating API calls."""

    def __init__(self, name: str, fresh: bool = False) -> None:
        self._path = CACHE_DIR / f"{name}.json"
        self._data: dict[str, Any] = {}
        if self._path.exists() and not fresh:
            self._data = json.loads(self._path.read_text(encoding="utf-8"))

    @staticmethod
    def key(*parts: object) -> str:
        return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()

    def get(self, key: str) -> Any:
        return self._data.get(key)

    def put(self, key: str, value: Any) -> None:
        self._data[key] = value
        CACHE_DIR.mkdir(exist_ok=True)
        self._path.write_text(json.dumps(self._data, ensure_ascii=False), encoding="utf-8")


async def patiently(operation: Callable[[], Awaitable[T]]) -> T:
    """Retry an operation for several minutes when a provider is rate limited or busy."""
    for attempt in range(1, PATIENCE + 1):
        try:
            return await operation()
        except (RateLimitedError, ServiceUnavailableError) as error:
            if attempt == PATIENCE:
                raise
            print(f"    waiting {PAUSE_SECONDS}s: {error.message}", flush=True)
            await asyncio.sleep(PAUSE_SECONDS)
    raise AssertionError("unreachable")


class CachingEmbedder(Embedder):
    """Embedder that never pays for the same text twice."""

    def __init__(self, settings: Settings, cache: Cache) -> None:
        super().__init__(settings=settings)
        self._cache = cache

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        s = self._settings
        keys = [Cache.key(s.embedding_model, s.embedding_dimensions, t) for t in texts]
        missing = [i for i, key in enumerate(keys) if self._cache.get(key) is None]
        if missing:
            batch = [texts[i] for i in missing]
            parent = super()._embed
            vectors = await patiently(lambda: parent(batch))
            for index, vector in zip(missing, vectors, strict=True):
                self._cache.put(keys[index], vector)
        return [self._cache.get(key) for key in keys]


def caching_ocr(cache: Cache) -> Callable[[bytes], Awaitable[str]]:
    async def run(png: bytes) -> str:
        key = hashlib.sha256(png).hexdigest()
        if cache.get(key) is None:
            cache.put(key, await patiently(lambda: ocr_page(png)))
        return cache.get(key)

    return run


JUDGE_PROMPT = """You grade answers from a document question-answering system. Be strict.
Return JSON only: {"faithfulness": number, "correctness": number, "reason": "short"}
- faithfulness: fraction (0 to 1) of factual claims in ANSWER that are directly supported by CONTEXT.
- correctness: 1 if ANSWER states every key fact of REFERENCE with no contradiction; 0.5 if it is
  partly right or misses a key fact; 0 if it is wrong or does not answer.
Ignore citation numbers such as [1] and differences of language or wording."""


class Judge:
    """LLM-as-a-judge running on a different model family than the answerer."""

    def __init__(self, settings: Settings, cache: Cache) -> None:
        self._settings = settings
        self._cache = cache

    async def grade(self, question: str, context: str, reference: str, answer: str) -> dict:
        model = self._settings.judge_model
        user = (
            f"QUESTION: {question}\n\nCONTEXT:\n{context}\n\n"
            f"REFERENCE: {reference}\n\nANSWER: {answer}"
        )
        key = Cache.key(model, JUDGE_PROMPT, user)
        if self._cache.get(key) is None:

            async def request() -> dict:
                response = await call_external(
                    "Judge",
                    lambda: groq_client().chat.completions.create(
                        model=model,
                        messages=[
                            {"role": "system", "content": JUDGE_PROMPT},
                            {"role": "user", "content": user},
                        ],
                        response_format={"type": "json_object"},
                        temperature=0,
                        reasoning_effort="low",
                        max_completion_tokens=1500,
                    ),
                    attempts=2,
                )
                data = json.loads(response.choices[0].message.content)
                return {
                    "faithfulness": min(1.0, max(0.0, float(data["faithfulness"]))),
                    "correctness": min(1.0, max(0.0, float(data["correctness"]))),
                    "reason": str(data.get("reason", "")),
                }

            self._cache.put(key, await patiently(request))
        return self._cache.get(key)
