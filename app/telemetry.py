"""Tracing of questions and aggregation of latency, token, cost and error metrics."""

import logging
import time
import uuid
from collections.abc import Awaitable
from datetime import UTC, datetime

from app.config import Settings, get_settings
from app.errors import AppError
from app.schemas import AskResponse, MetricsResponse, Trace, TraceView
from app.services.vector_store import VectorStore

logger = logging.getLogger(__name__)

RECENT_LIMIT = 20


def percentile(values: list[int], fraction: float) -> int:
    """Nearest-rank percentile; 0 for an empty list."""
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))] if ordered else 0


class Telemetry:
    """Record every question and summarise the records.

    Traces are kept in Qdrant so they survive serverless restarts.
    """

    def __init__(self, store: VectorStore, settings: Settings | None = None) -> None:
        self._store = store
        self._settings = settings or get_settings()

    async def observe(
        self, owner_id: str, request_id: str, operation: Awaitable[AskResponse]
    ) -> AskResponse:
        """Await a question pipeline and record its outcome, success or failure."""
        started = time.perf_counter()
        response: AskResponse | None = None
        status, http_status = "internal_error", 500
        try:
            response = await operation
            status, http_status = response.status, 200
            return response
        except AppError as error:
            status, http_status = error.code, error.status_code
            raise
        finally:
            usage = response.usage if response else None
            model = response.model if response else None
            await self._record(
                Trace(
                    trace_id=str(uuid.uuid4()),
                    request_id=request_id,
                    owner_id=owner_id,
                    created_at=datetime.now(UTC),
                    status=status,
                    http_status=http_status,
                    model=model,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    timings_ms=response.timings_ms if response else {},
                    chunk_count=response.chunk_count if response else 0,
                    input_tokens=usage.input_tokens if usage else 0,
                    output_tokens=usage.output_tokens if usage else 0,
                    cost_usd=self.cost(model, usage.input_tokens, usage.output_tokens) if usage else 0.0,
                )
            )

    def cost(self, model: str | None, input_tokens: int, output_tokens: int) -> float:
        """Estimated cost of one completion in USD."""
        input_price, output_price = self._settings.model_prices.get(model or "", (0.0, 0.0))
        return (input_tokens * input_price + output_tokens * output_price) / 1_000_000

    async def summary(self, owner_id: str) -> MetricsResponse:
        """Aggregate the owner's most recent traces."""
        await self._store.ensure_collections()
        traces = await self._store.list_traces(owner_id, self._settings.metrics_window)
        total = len(traces)
        failures = sum(t.http_status == 429 or t.http_status >= 500 for t in traces)
        completed = [t for t in traces if t.http_status == 200]
        modelled = [t for t in completed if t.model]
        steps = {step for t in completed for step in t.timings_ms}
        cost = sum(t.cost_usd for t in traces)
        return MetricsResponse(
            requests=total,
            answered=sum(t.status == "answered" for t in traces),
            blocked=sum(t.status == "blocked_question" for t in traces),
            errors=failures,
            error_rate=round(failures / total, 4) if total else 0.0,
            latency_p50_ms=percentile([t.latency_ms for t in completed], 0.5),
            latency_p95_ms=percentile([t.latency_ms for t in completed], 0.95),
            step_p50_ms={
                step: percentile([t.timings_ms[step] for t in completed if step in t.timings_ms], 0.5)
                for step in sorted(steps)
            },
            input_tokens=sum(t.input_tokens for t in traces),
            output_tokens=sum(t.output_tokens for t in traces),
            total_cost_usd=round(cost, 6),
            cost_per_question_usd=round(cost / len(modelled), 6) if modelled else 0.0,
            recent=[TraceView(**t.model_dump(include=set(TraceView.model_fields)))
                    for t in traces[:RECENT_LIMIT]],
        )

    async def _record(self, trace: Trace) -> None:
        """Store a trace; monitoring problems never fail the user's request."""
        logger.info(
            "trace request_id=%s status=%s latency_ms=%d steps=%s tokens=%d/%d",
            trace.request_id, trace.status, trace.latency_ms, trace.timings_ms,
            trace.input_tokens, trace.output_tokens,
        )
        try:
            await self._store.ensure_collections()
            await self._store.save_trace(trace)
        except AppError:
            logger.warning("Could not store trace for request_id=%s", trace.request_id)
