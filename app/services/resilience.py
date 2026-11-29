"""Timeouts, retries and error translation for every external call."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar

import groq
import httpx
from qdrant_client.http.exceptions import ResponseHandlingException
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential_jitter

from app.config import get_settings
from app.errors import AppError, RateLimitedError, ServiceUnavailableError

logger = logging.getLogger(__name__)

T = TypeVar("T")

TRANSIENT_STATUS_CODES = {408, 429, 500, 502, 503, 504}
TRANSIENT_ERRORS = (
    TimeoutError,
    ConnectionError,
    httpx.TransportError,
    groq.APIConnectionError,
    ResponseHandlingException,
)


def status_of(error: BaseException) -> int | None:
    """Return the HTTP status carried by a provider exception, if any."""
    for attribute in ("status_code", "code"):
        value = getattr(error, attribute, None)
        if isinstance(value, int):
            return value
    return None


def is_transient(error: BaseException) -> bool:
    """Tell whether retrying the call could succeed."""
    return isinstance(error, TRANSIENT_ERRORS) or status_of(error) in TRANSIENT_STATUS_CODES


async def call_external(
    service: str,
    operation: Callable[[], Awaitable[T]],
    *,
    attempts: int | None = None,
    timeout: float | None = None,
) -> T:
    """Run ``operation`` with a timeout and exponential backoff.

    Raises:
        RateLimitedError: the provider kept answering 429.
        ServiceUnavailableError: any other failure after the retries.
    """
    settings = get_settings()
    retrying = AsyncRetrying(
        stop=stop_after_attempt(attempts or settings.max_retries),
        wait=wait_exponential_jitter(initial=1, max=20),
        retry=retry_if_exception(is_transient),
        reraise=True,
    )
    try:
        async for attempt in retrying:
            with attempt:
                return await asyncio.wait_for(
                    operation(), timeout or settings.request_timeout_seconds
                )
    except AppError:
        raise
    except Exception as error:
        # Only the type and status are logged: provider messages may echo input.
        logger.warning("%s call failed: %s (status %s)", service, type(error).__name__, status_of(error))
        if status_of(error) == 429:
            raise RateLimitedError(f"{service} rate limit reached. Please retry shortly.") from error
        raise ServiceUnavailableError(f"{service} is unavailable or timed out.") from error
    raise ServiceUnavailableError(f"{service} returned no result.")  # pragma: no cover
