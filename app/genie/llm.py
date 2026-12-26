"""Talks to the AI models. OpenAI first, then Gemini, then Groq.

All three offer the same "chat completions" API, so one small client works for all of them.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx2

from app.config import get_settings

log = logging.getLogger(__name__)

URLS = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    "groq": "https://api.groq.com/openai/v1/chat/completions",
}
# OpenAI accepts tools on this API only with its extra "reasoning" step turned off.
EXTRA = {"openai": {"reasoning_effort": "none"}}
MAX_WAIT = 12  # longest pause, in seconds, when every model says "too many requests"


class LlmUnavailable(Exception):
    """No model could answer."""


class _TryNext(Exception):
    def __init__(self, reason: str, retry_after: float | None = None):
        super().__init__(reason)
        self.retry_after = retry_after


@dataclass
class Reply:
    message: dict  # the assistant message, ready to be added to the conversation
    model: str
    tokens_in: int = 0
    tokens_out: int = 0


def configured_models() -> list[tuple[str, str, str]]:
    """(provider, model, key) for each model that has a key."""
    settings = get_settings()
    keys = {
        "openai": settings.openai_api_key,
        "gemini": settings.gemini_api_key,
        "groq": settings.groq_api_key,
    }
    pairs = [entry.strip().split(":", 1) for entry in settings.genie_models.split(",") if entry.strip()]
    return [(provider, model, keys[provider]) for provider, model in pairs if keys.get(provider)]


def _for_provider(provider: str, messages: list[dict]) -> list[dict]:
    """Gemini attaches private data to its tool calls and needs it back. Others reject it."""
    if provider == "gemini":
        return messages
    cleaned = []
    for message in messages:
        if message.get("tool_calls"):
            calls = [{k: v for k, v in c.items() if k != "extra_content"} for c in message["tool_calls"]]
            message = message | {"tool_calls": calls}
        cleaned.append(message)
    return cleaned


class Llm:
    """Use one per user message. If a model fails, the rest of that message uses the next one."""

    def __init__(self, on_text: Callable[[str], Awaitable[None]]):
        self.models = configured_models()
        self.on_text = on_text

    async def ask(self, messages: list[dict], tools: list[dict]) -> Reply:
        if not self.models:
            raise LlmUnavailable("No AI key is set.")
        for attempt in range(2):
            waits = []
            for index, (provider, model, key) in enumerate(self.models):
                try:
                    reply = await self._stream(provider, model, key, messages, tools)
                    self.models = self.models[index:]
                    return reply
                except _TryNext as problem:
                    log.warning("%s:%s failed: %s", provider, model, problem)
                    if problem.retry_after is not None:
                        waits.append(problem.retry_after)
            if attempt or not waits or min(waits) > MAX_WAIT:
                break
            await asyncio.sleep(min(waits))
        raise LlmUnavailable("All AI models failed.")

    async def _stream(self, provider: str, model: str, key: str, messages: list[dict], tools: list[dict]):
        body = {
            "model": model,
            "messages": _for_provider(provider, messages),
            "tools": tools,
            "temperature": 0.2,
            "stream": True,
            "stream_options": {"include_usage": True},
            **EXTRA.get(provider, {}),
        }
        reply = Reply(message={"role": "assistant", "content": ""}, model=f"{provider}:{model}")
        calls: dict[int, dict] = {}
        said_something = False
        try:
            async with (
                httpx2.AsyncClient(timeout=httpx2.Timeout(8, connect=4)) as http,
                http.stream(
                    "POST", URLS[provider], json=body, headers={"Authorization": f"Bearer {key}"}
                ) as response,
            ):
                if response.status_code != 200:
                    detail = (await response.aread()).decode(errors="replace")[:300]
                    wait = None
                    if response.status_code == 429:
                        try:
                            wait = float(response.headers.get("retry-after", "8"))
                        except ValueError:
                            wait = 8.0
                    raise _TryNext(f"HTTP {response.status_code}: {detail}", wait)
                async for line in response.aiter_lines():
                    if not line.startswith("data:") or line.strip() == "data: [DONE]":
                        continue
                    chunk = json.loads(line[5:])
                    if usage := chunk.get("usage"):
                        reply.tokens_in = usage.get("prompt_tokens") or 0
                        # Count hidden "thinking" tokens too, because they are billed as output.
                        reply.tokens_out = (usage.get("total_tokens") or 0) - reply.tokens_in
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if text := delta.get("content"):
                            said_something = True
                            reply.message["content"] += text
                            await self.on_text(text)
                        for part in delta.get("tool_calls") or []:
                            _merge_call(calls, part)
        except (httpx2.HTTPError, json.JSONDecodeError) as exc:
            if said_something:  # the user already saw half an answer, so don't start another
                raise LlmUnavailable("The answer was cut off.") from exc
            raise _TryNext(type(exc).__name__) from exc
        if calls:
            reply.message["tool_calls"] = list(calls.values())
        elif not reply.message["content"].strip():
            raise _TryNext("empty answer")
        return reply


def _merge_call(calls: dict[int, dict], part: dict) -> None:
    """A tool call can arrive in pieces. Join them."""
    index = part.get("index")
    if index is None:
        index = len(calls)
    call = calls.setdefault(index, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
    call["id"] = part.get("id") or call["id"] or f"call_{index}"
    if extra := part.get("extra_content"):
        call["extra_content"] = extra
    function = part.get("function") or {}
    call["function"]["name"] += function.get("name") or ""
    call["function"]["arguments"] += function.get("arguments") or ""
