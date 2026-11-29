"""Answer model with automatic fallback: Gemini primary, Gemini fallback, Groq."""

import logging
import time
from dataclasses import dataclass

from google.genai import types

from app.config import Settings, get_settings
from app.errors import AppError, ServiceUnavailableError
from app.services.clients import gemini_client, groq_client
from app.services.resilience import call_external

logger = logging.getLogger(__name__)


@dataclass
class LLMResult:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


class LLMService:
    """Request a JSON completion, moving to the next model when one fails."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._cooldown: dict[str, float] = {}

    async def complete(self, system: str, user: str) -> LLMResult:
        """Return the first successful completion from the model chain."""
        s = self._settings
        chain = [
            (s.llm_model, self._gemini, 1),
            (s.gemini_fallback_model, self._gemini, 2),
            (s.fallback_llm_model, self._groq, 2),
        ]
        now = time.monotonic()
        # Skip recently failing models, unless that would leave nothing to try.
        available = [c for c in chain if self._cooldown.get(c[0], 0) <= now] or chain
        failure: AppError = ServiceUnavailableError("The language model is unavailable.")
        for model, provider, attempts in available:
            try:
                return await call_external(
                    "Language model",
                    lambda: provider(model, system, user),
                    attempts=attempts,
                    timeout=s.llm_attempt_timeout_seconds,
                )
            except AppError as error:
                failure = error
                self._cooldown[model] = time.monotonic() + s.model_cooldown_seconds
                logger.warning("Model %s failed, trying the next one", model)
        raise failure

    async def _gemini(self, model: str, system: str, user: str) -> LLMResult:
        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            temperature=self._settings.llm_temperature,
            max_output_tokens=self._settings.max_answer_tokens,
        )
        response = await gemini_client().aio.models.generate_content(
            model=model, contents=user, config=config
        )
        if not response.text:
            raise ServiceUnavailableError("The language model returned an empty answer.")
        usage = response.usage_metadata
        return LLMResult(
            response.text,
            model,
            (usage.prompt_token_count or 0) if usage else 0,
            (usage.candidates_token_count or 0) if usage else 0,
        )

    async def _groq(self, model: str, system: str, user: str) -> LLMResult:
        response = await groq_client().chat.completions.create(
            model=model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_object"},
            temperature=self._settings.llm_temperature,
            max_completion_tokens=self._settings.max_answer_tokens,
        )
        text = response.choices[0].message.content
        if not text:
            raise ServiceUnavailableError("The language model returned an empty answer.")
        usage = response.usage
        return LLMResult(
            text,
            model,
            usage.prompt_tokens if usage else 0,
            usage.completion_tokens if usage else 0,
        )
