"""Service wiring and FastAPI dependencies."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.auth import AuthService
from app.config import Settings, get_settings
from app.errors import UnauthorizedError
from app.generation import AnswerService
from app.ingestion.extract import OcrFunction
from app.ingestion.upload import IngestionService
from app.rate_limit import RateLimiter
from app.retrieval import Retriever
from app.services.embeddings import Embedder
from app.services.llm import LLMService
from app.services.ocr import ocr_page
from app.services.prompt_guard import PromptGuard
from app.services.vector_store import VectorStore
from app.services.web_search import WebSearch
from app.telemetry import Telemetry


@dataclass
class Services:
    """Long-lived objects shared by all requests."""

    settings: Settings
    store: VectorStore
    ingestion: IngestionService
    answers: AnswerService
    auth: AuthService
    limiter: RateLimiter
    telemetry: Telemetry


def build_services(
    settings: Settings | None = None,
    store: VectorStore | None = None,
    embedder: Embedder | None = None,
    llm: LLMService | None = None,
    guard: PromptGuard | None = None,
    ocr: OcrFunction = ocr_page,
    web: WebSearch | None = None,
) -> Services:
    """Create the service graph; tests pass offline replacements."""
    settings = settings or get_settings()
    web = web or (WebSearch(settings) if settings.web_search_ready else None)
    store = store or VectorStore(settings=settings)
    embedder = embedder or Embedder(settings=settings)
    retriever = Retriever(store, embedder, settings)
    return Services(
        settings=settings,
        store=store,
        ingestion=IngestionService(store, embedder, ocr, settings),
        answers=AnswerService(
            retriever, llm or LLMService(settings), guard or PromptGuard(settings), settings, web
        ),
        auth=AuthService(store, settings),
        limiter=RateLimiter(),
        telemetry=Telemetry(store, settings),
    )


def get_services(request: Request) -> Services:
    return request.app.state.services


ServicesDep = Annotated[Services, Depends(get_services)]
bearer = HTTPBearer(auto_error=False, description="Access token from /api/auth/login")


def current_user(
    services: ServicesDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> str:
    """Return the authenticated user id, applying the per-user rate limit."""
    if credentials is None:
        raise UnauthorizedError()
    user_id = services.auth.verify(credentials.credentials)
    services.limiter.check(f"user:{user_id}", services.settings.rate_limit_per_minute)
    return user_id


def limit_auth(request: Request, services: ServicesDep) -> None:
    """Slow down password guessing from one address."""
    # Vercel sets x-real-ip itself, so clients cannot spoof it there.
    address = request.headers.get("x-real-ip") or (request.client.host if request.client else "?")
    services.limiter.check(f"auth:{address}", services.settings.auth_rate_limit_per_minute)


UserDep = Annotated[str, Depends(current_user)]
