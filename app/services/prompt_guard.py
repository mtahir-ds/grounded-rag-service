"""Multilingual jailbreak classifier (Llama Prompt Guard 2 on Groq)."""

import logging

from app.config import Settings, get_settings
from app.errors import AppError
from app.services.clients import groq_client
from app.services.resilience import call_external

logger = logging.getLogger(__name__)


class PromptGuard:
    """Flag questions that a classifier considers malicious."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    async def is_malicious(self, question: str) -> bool:
        """Return True for likely injections.

        Fails open when the classifier is unavailable: pattern checks, the
        hardened prompt and output checks still protect the request.
        """
        s = self._settings
        if not s.prompt_guard_enabled:
            return False
        try:
            response = await call_external(
                "Prompt guard",
                lambda: groq_client().chat.completions.create(
                    model=s.prompt_guard_model,
                    messages=[{"role": "user", "content": question}],
                ),
                attempts=1,
                timeout=5,
            )
            return float(response.choices[0].message.content) >= s.prompt_guard_threshold
        except (AppError, TypeError, ValueError):
            logger.warning("Prompt guard unavailable; continuing with other guardrails")
            return False
