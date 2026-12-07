"""Answer model with automatic fallback: Gemini primary, Gemini fallback, Groq."""

import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import groq
from google.genai import types

from app.config import Settings, get_settings
from app.errors import AppError, ServiceUnavailableError
from app.services.clients import gemini_client, groq_client
from app.services.resilience import call_external

logger = logging.getLogger(__name__)

# The one tool the model may call. The model, not the code, decides when to use it.
WEB_SEARCH_TOOL = {
    "name": "web_search",
    "description": (
        "Search the public web. Call it only when the user's documents do not contain "
        "the answer to a factual question."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Short search query written from the question only."}
        },
        "required": ["query"],
    },
}


@dataclass
class ToolCall:
    name: str
    arguments: dict
    id: str = "call_1"
    raw: object | None = field(default=None, repr=False)  # provider turn, replayed to the same provider


@dataclass
class LLMResult:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    tool_call: ToolCall | None = None


class LLMService:
    """Request a completion, moving to the next model when one fails."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._cooldown: dict[str, float] = {}

    async def complete(self, system: str, user: str) -> LLMResult:
        """Return the first successful JSON completion from the model chain."""
        return await self._run(lambda kind: self._provider(kind), system, user)

    async def converse(
        self, system: str, messages: list[dict], tools: list[dict], allow_tools: bool = True
    ) -> LLMResult:
        """One turn of a tool-calling conversation, with the same fallback chain.

        ``messages`` are provider-neutral: ``{"role": "user", "content": str}``,
        ``{"role": "call", "call": ToolCall}`` and
        ``{"role": "result", "call": ToolCall, "content": str}``.
        """
        return await self._run(
            lambda kind: self._chat_provider(kind), system, messages, tools, allow_tools
        )

    def _provider(self, kind: str) -> Callable[..., Awaitable[LLMResult]]:
        return self._gemini if kind == "gemini" else self._groq

    def _chat_provider(self, kind: str) -> Callable[..., Awaitable[LLMResult]]:
        return self._gemini_chat if kind == "gemini" else self._groq_chat

    async def _run(self, pick: Callable[[str], Callable[..., Awaitable[LLMResult]]], *args: object) -> LLMResult:
        s = self._settings
        chain = [
            (s.llm_model, "gemini", 1),
            (s.gemini_fallback_model, "gemini", 2),
            (s.fallback_llm_model, "groq", 2),
        ]
        now = time.monotonic()
        # Skip recently failing models, unless that would leave nothing to try.
        available = [c for c in chain if self._cooldown.get(c[0], 0) <= now] or chain
        failure: AppError = ServiceUnavailableError("The language model is unavailable.")
        for model, kind, attempts in available:
            provider = pick(kind)
            try:
                return await call_external(
                    "Language model",
                    lambda model=model, provider=provider: provider(model, *args),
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

    # -- tool calling -------------------------------------------------------
    # JSON mode cannot be combined with tools, so these turns rely on the prompt
    # for the JSON reply format and the caller parses it leniently.

    async def _gemini_chat(
        self, model: str, system: str, messages: list[dict], tools: list[dict], allow_tools: bool
    ) -> LLMResult:
        contents: list[types.Content] = []
        for message in messages:
            if message["role"] == "user":
                contents.append(types.Content(role="user", parts=[types.Part.from_text(text=message["content"])]))
                continue
            call: ToolCall = message["call"]
            if message["role"] == "call":
                contents.append(
                    call.raw
                    if isinstance(call.raw, types.Content)
                    else types.Content(
                        role="model",
                        parts=[types.Part(function_call=types.FunctionCall(name=call.name, args=call.arguments))],
                    )
                )
            else:
                part = types.Part.from_function_response(name=call.name, response={"result": message["content"]})
                contents.append(types.Content(role="user", parts=[part]))
        declarations = [
            types.FunctionDeclaration(name=t["name"], description=t["description"], parameters_json_schema=t["parameters"])
            for t in tools
        ]
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[types.Tool(function_declarations=declarations)],
            tool_config=types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(mode="AUTO" if allow_tools else "NONE")
            ),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            temperature=self._settings.llm_temperature,
            max_output_tokens=self._settings.max_answer_tokens,
        )
        response = await gemini_client().aio.models.generate_content(model=model, contents=contents, config=config)
        usage = response.usage_metadata
        tokens = ((usage.prompt_token_count or 0) if usage else 0, (usage.candidates_token_count or 0) if usage else 0)
        calls = response.function_calls
        if calls and allow_tools:
            raw = response.candidates[0].content if response.candidates else None
            return LLMResult(
                "", model, *tokens,
                tool_call=ToolCall(calls[0].name or "", dict(calls[0].args or {}), calls[0].id or "call_1", raw),
            )
        text = "".join(p.text or "" for p in (response.candidates[0].content.parts or []) if not p.thought) if response.candidates and response.candidates[0].content else ""
        if not text.strip():
            raise ServiceUnavailableError("The language model returned an empty answer.")
        return LLMResult(text, model, *tokens)

    @staticmethod
    def _recover_reply(error: groq.BadRequestError, tool_names: set[str]) -> str | None:
        """Some Groq models send their final JSON reply as a call to a tool named "JSON".

        Groq rejects that call but returns the text in the error, so the reply is not lost.
        """
        body = error.body if isinstance(error.body, dict) else {}
        detail = body.get("error", body)
        failed = detail.get("failed_generation") if isinstance(detail, dict) else None
        if not isinstance(failed, str) or detail.get("code") != "tool_use_failed":
            return None
        try:
            data = json.loads(failed)
        except json.JSONDecodeError:
            return None
        arguments = data.get("arguments") if isinstance(data, dict) else None
        if not isinstance(arguments, dict) or data.get("name") in tool_names or "status" not in arguments:
            return None
        return json.dumps(arguments)

    async def _groq_chat(
        self, model: str, system: str, messages: list[dict], tools: list[dict], allow_tools: bool
    ) -> LLMResult:
        chat: list[dict] = [{"role": "system", "content": system}]
        for message in messages:
            if message["role"] == "user":
                chat.append({"role": "user", "content": message["content"]})
                continue
            call: ToolCall = message["call"]
            call_id = call.id or "call_1"
            if message["role"] == "call":
                chat.append({
                    "role": "assistant", "content": None,
                    "tool_calls": [{"id": call_id, "type": "function",
                                    "function": {"name": call.name, "arguments": json.dumps(call.arguments)}}],
                })
            else:
                chat.append({"role": "tool", "tool_call_id": call_id, "content": message["content"]})
        try:
            response = await groq_client().chat.completions.create(
                model=model,
                messages=chat,
                tools=[{"type": "function", "function": t} for t in tools],
                tool_choice="auto" if allow_tools else "none",
                temperature=self._settings.llm_temperature,
                max_completion_tokens=self._settings.max_answer_tokens,
            )
        except groq.BadRequestError as error:
            recovered = self._recover_reply(error, {t["name"] for t in tools})
            if recovered is None:
                raise
            return LLMResult(recovered, model)
        reply = response.choices[0].message
        usage = response.usage
        tokens = (usage.prompt_tokens if usage else 0, usage.completion_tokens if usage else 0)
        if reply.tool_calls and allow_tools:
            requested = reply.tool_calls[0]
            try:
                arguments = json.loads(requested.function.arguments or "{}")
            except json.JSONDecodeError:
                arguments = {}
            return LLMResult("", model, *tokens, tool_call=ToolCall(requested.function.name, arguments, requested.id))
        if not reply.content:
            raise ServiceUnavailableError("The language model returned an empty answer.")
        return LLMResult(reply.content, model, *tokens)
