"""Web search tool (Tavily). Results are untrusted data and are filtered before use."""

import logging
from dataclasses import dataclass

import httpx

from app.config import Settings, get_settings
from app.guardrails import looks_like_injection
from app.services.resilience import call_external

logger = logging.getLogger(__name__)

TAVILY_URL = "https://api.tavily.com/search"
SERVICE = "Web search"


@dataclass
class WebResult:
    title: str
    url: str
    content: str


class SearchHTTPError(Exception):
    """Carries the HTTP status so the retry logic can tell transient errors apart."""

    def __init__(self, status_code: int) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


class WebSearch:
    """Search the public web. Only the query leaves the service, never document text."""

    def __init__(
        self, settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._settings = settings or get_settings()
        self._transport = transport

    async def search(self, query: str) -> list[WebResult]:
        """Return up to ``web_search_max_results`` safe results for ``query``."""
        s = self._settings
        key = s.tavily_api_key.get_secret_value()

        async def request() -> dict:
            async with httpx.AsyncClient(timeout=s.web_search_timeout_seconds, transport=self._transport) as client:
                response = await client.post(
                    TAVILY_URL,
                    headers={"Authorization": f"Bearer {key}"},
                    json={"query": query, "max_results": s.web_search_max_results, "search_depth": "basic"},
                )
            if response.status_code >= 400:
                raise SearchHTTPError(response.status_code)
            return response.json()

        data = await call_external(
            SERVICE, request, attempts=2, timeout=s.web_search_timeout_seconds + 2
        )
        return self._clean(data.get("results") or [])

    def _clean(self, raw: list[dict]) -> list[WebResult]:
        """Keep http(s) pages once each, trim them, and drop text that gives instructions."""
        results: list[WebResult] = []
        seen: set[str] = set()
        for item in raw:
            url = str(item.get("url") or "")
            title = " ".join(str(item.get("title") or "").split())[:200]
            content = " ".join(str(item.get("content") or "").split())[: self._settings.web_snippet_chars]
            if not url.startswith(("http://", "https://")) or url in seen or not content:
                continue
            if looks_like_injection(content) or looks_like_injection(title):
                logger.warning("Dropped a web result that contains instruction-like text")
                continue
            seen.add(url)
            results.append(WebResult(title or url, url, content))
        return results[: self._settings.web_search_max_results]

