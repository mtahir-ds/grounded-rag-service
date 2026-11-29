"""Cross-cutting HTTP concerns: request ids, logging and error responses."""

import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.errors import AppError
from app.schemas import ErrorDetail, ErrorResponse

logger = logging.getLogger("app.requests")


def configure_logging(level: str) -> None:
    """Send application logs to stderr. Questions, documents and secrets are never logged."""
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for noisy in ("httpx", "google_genai", "groq"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def error_response(
    request: Request, status: int, code: str, message: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    detail = ErrorDetail(
        code=code, message=message, request_id=getattr(request.state, "request_id", "-")
    )
    return JSONResponse(ErrorResponse(error=detail).model_dump(), status_code=status, headers=headers)


async def _app_error(request: Request, error: AppError) -> JSONResponse:
    headers = {401: {"WWW-Authenticate": "Bearer"}, 429: {"Retry-After": "60"}}
    return error_response(
        request, error.status_code, error.code, error.message, headers.get(error.status_code)
    )


async def _validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    # Field names and reasons only: submitted values are not echoed back.
    problems = "; ".join(
        f"{'.'.join(str(p) for p in e['loc'][1:]) or e['loc'][0]}: {e['msg']}" for e in error.errors()
    )
    return error_response(request, 422, "invalid_request", problems)


async def _http_error(request: Request, error: HTTPException) -> JSONResponse:
    code = {404: "not_found", 405: "method_not_allowed", 413: "file_too_large"}.get(
        error.status_code, "http_error"
    )
    return error_response(request, error.status_code, code, str(error.detail))


async def _log_requests(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Attach a request id, log latency and turn unexpected errors into a clean 500."""
    request.state.request_id = uuid.uuid4().hex[:12]
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("request_id=%s unhandled error", request.state.request_id)
        response = error_response(request, 500, "internal_error", AppError.default_message)
    latency = (time.perf_counter() - started) * 1000
    logger.info(
        "request_id=%s method=%s path=%s status=%d latency_ms=%.0f",
        request.state.request_id, request.method, request.url.path, response.status_code, latency,
    )
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    if request.url.path not in ("/docs", "/redoc"):  # those pages load assets from a CDN
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
    return response


def install(app: FastAPI) -> None:
    """Register the middleware and error handlers."""
    app.middleware("http")(_log_requests)
    app.add_exception_handler(AppError, _app_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(HTTPException, _http_error)
