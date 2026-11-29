"""API routes and application entry point. Business logic lives in the services."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, File, Request, Response, UploadFile, status
from fastapi.staticfiles import StaticFiles

from app import http
from app.config import BASE_DIR, get_settings
from app.dependencies import Services, ServicesDep, UserDep, build_services, limit_auth
from app.schemas import (
    AskRequest,
    AskResponse,
    Credentials,
    DocumentList,
    DocumentView,
    ErrorResponse,
    MetricsResponse,
    TokenResponse,
    UserResponse,
)


def errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    """Document the error responses of a route."""
    return {code: {"model": ErrorResponse} for code in codes}


auth = APIRouter(prefix="/api/auth", tags=["Authentication"], dependencies=[Depends(limit_auth)])
documents = APIRouter(prefix="/api/documents", tags=["Documents"])
chat = APIRouter(prefix="/api/chat", tags=["Questions"])
system = APIRouter(tags=["System"])


@auth.post("/signup", status_code=201, response_model=UserResponse, responses=errors(409, 422, 429, 503))
async def signup(credentials: Credentials, services: ServicesDep):
    """Create an account. The password is stored only as a bcrypt hash."""
    return await services.auth.signup(credentials)


@auth.post("/login", response_model=TokenResponse, responses=errors(401, 422, 429, 503))
async def login(credentials: Credentials, services: ServicesDep):
    """Exchange a username and password for a JWT access token."""
    return await services.auth.login(credentials)


@documents.post(
    "/upload",
    status_code=201,
    response_model=DocumentView,
    responses=errors(400, 401, 409, 413, 415, 422, 429, 503),
)
async def upload_document(
    user_id: UserDep,
    services: ServicesDep,
    file: Annotated[UploadFile, File(description="PDF, DOCX, PPTX, TXT or MD file")],
):
    """Validate, extract, chunk, embed and store a document."""
    # Read one byte past the limit so oversized files are detected without buffering them.
    data = await file.read(services.settings.max_upload_mb * 1024 * 1024 + 1)
    return await services.ingestion.ingest(user_id, file.filename or "", data)


@documents.get("", response_model=DocumentList, responses=errors(401, 429, 503))
async def list_documents(user_id: UserDep, services: ServicesDep):
    """List the caller's documents, newest first."""
    records = await services.ingestion.list_documents(user_id)
    return {"count": len(records), "documents": [r.model_dump() for r in records]}


@documents.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=errors(401, 404, 422, 429, 503),
)
async def delete_document(document_id: uuid.UUID, user_id: UserDep, services: ServicesDep):
    """Delete a document together with all of its vectors."""
    await services.ingestion.delete(user_id, str(document_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@chat.post("/ask", response_model=AskResponse, responses=errors(400, 401, 404, 422, 429, 503))
async def ask(body: AskRequest, request: Request, user_id: UserDep, services: ServicesDep):
    """Answer a question with citations, or say that the documents do not contain it."""
    return await services.telemetry.observe(
        user_id, request.state.request_id, services.answers.ask(user_id, body)
    )


@system.get("/api/metrics", response_model=MetricsResponse, responses=errors(401, 429, 503))
async def metrics(user_id: UserDep, services: ServicesDep):
    """Latency percentiles, tokens, estimated cost and error rate of the caller's questions."""
    return await services.telemetry.summary(user_id)


@system.get("/health", responses=errors(503))
async def health(services: ServicesDep) -> dict[str, str]:
    """Report whether the service and its vector database are reachable."""
    await services.store.ping()
    return {"status": "ok"}


def create_app(services: Services | None = None) -> FastAPI:
    """Build the application."""
    http.configure_logging(get_settings().log_level)
    application = FastAPI(
        title="Grounded RAG Service",
        version="1.0.0",
        description="Upload documents and ask questions answered with verifiable citations.",
    )
    application.state.services = services or build_services()
    http.install(application)
    for router in (auth, documents, chat, system):
        application.include_router(router)
    # Mounted last so API routes take precedence over static files.
    application.mount("/", StaticFiles(directory=BASE_DIR / "frontend", html=True), name="frontend")
    return application


app = create_app()
