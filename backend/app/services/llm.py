"""Thin wrapper around the LLM so the rest of the app never touches an SDK.

Providers (LLM_PROVIDER in .env):
  anthropic -> official Anthropic SDK
  openai    -> any OpenAI-compatible HTTP API (Gemini, Groq, OpenRouter, ...), called with httpx
"""
import json
import time
from collections.abc import Iterator
from dataclasses import dataclass

import anthropic
import httpx

from app.config import settings

_client: anthropic.Anthropic | None = None
RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 6


class LLMNotConfigured(RuntimeError):
    pass


class LLMError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(f"{status}: {message}")
        self.status = status
        self.message = message


@dataclass
class LLMResult:
    text: str
    input_tokens: int
    output_tokens: int


def is_configured() -> bool:
    if settings.llm_provider == "openai":
        return bool(settings.llm_api_key)
    return bool(settings.anthropic_api_key)


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)  # rough rule of thumb, used only if the API reports no usage


# ----------------------------------------------------------------------------- Anthropic
def _anthropic() -> anthropic.Anthropic:
    global _client
    if not settings.anthropic_api_key:
        raise LLMNotConfigured("ANTHROPIC_API_KEY is not set in backend/.env")
    if _client is None:
        _client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    return _client


def _anthropic_complete(system: str, user: str, max_tokens: int) -> LLMResult:
    response = _anthropic().messages.create(
        model=settings.llm_model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    text = "".join(block.text for block in response.content if block.type == "text")
    return LLMResult(text, response.usage.input_tokens, response.usage.output_tokens)


def _anthropic_stream(system: str, user: str, max_tokens: int) -> Iterator[tuple[str, object]]:
    with _anthropic().messages.stream(
        model=settings.llm_model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
    ) as response:
        for text in response.text_stream:
            yield "token", text
        final = response.get_final_message()
    yield "usage", (final.usage.input_tokens, final.usage.output_tokens)


# ----------------------------------------------------------------------------- OpenAI-compatible
def _openai_request(system: str, user: str, max_tokens: int, stream: bool) -> tuple[str, dict, dict]:
    if not settings.llm_api_key:
        raise LLMNotConfigured("LLM_API_KEY is not set in backend/.env")
    url = settings.llm_base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {settings.llm_api_key}"}
    payload = {
        "model": settings.llm_model,
        "max_tokens": max_tokens + settings.llm_extra_tokens,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    if settings.llm_reasoning_effort:
        payload["reasoning_effort"] = settings.llm_reasoning_effort
    if stream:
        payload["stream"] = True
    return url, headers, payload


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    try:
        return min(float(response.headers["retry-after"]), 60.0)
    except (KeyError, ValueError):
        return min(5.0 * 2**attempt, 60.0)  # 5s, 10s, 20s, 40s, 60s: free tiers limit requests per minute


def _openai_complete(system: str, user: str, max_tokens: int) -> LLMResult:
    url, headers, payload = _openai_request(system, user, max_tokens, stream=False)
    for attempt in range(MAX_ATTEMPTS):
        response = httpx.post(url, headers=headers, json=payload, timeout=120)
        if response.status_code in RETRY_STATUS and attempt < MAX_ATTEMPTS - 1:
            time.sleep(_retry_delay(response, attempt))
            continue
        if response.status_code >= 400:
            raise LLMError(response.status_code, response.text[:300])
        data = response.json()
        text = (data["choices"][0]["message"].get("content") or "")
        usage = data.get("usage") or {}
        return LLMResult(
            text,
            usage.get("prompt_tokens") or _estimate_tokens(system + user),
            usage.get("completion_tokens") or _estimate_tokens(text),
        )
    raise LLMError(429, "Rate limited")


def _openai_stream(system: str, user: str, max_tokens: int) -> Iterator[tuple[str, object]]:
    url, headers, payload = _openai_request(system, user, max_tokens, stream=True)
    with httpx.Client(timeout=httpx.Timeout(120, connect=15)) as client:
        for attempt in range(MAX_ATTEMPTS):
            with client.stream("POST", url, headers=headers, json=payload) as response:
                if response.status_code in RETRY_STATUS and attempt < MAX_ATTEMPTS - 1:
                    response.read()
                    time.sleep(_retry_delay(response, attempt))
                    continue
                if response.status_code >= 400:
                    response.read()
                    raise LLMError(response.status_code, response.text[:300])

                pieces: list[str] = []
                usage = None
                for line in response.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    usage = chunk.get("usage") or (chunk.get("x_groq") or {}).get("usage") or usage
                    for choice in chunk.get("choices") or []:
                        piece = (choice.get("delta") or {}).get("content")
                        if piece:
                            pieces.append(piece)
                            yield "token", piece
                usage = usage or {}
                yield "usage", (
                    usage.get("prompt_tokens") or _estimate_tokens(system + user),
                    usage.get("completion_tokens") or _estimate_tokens("".join(pieces)),
                )
                return


# ----------------------------------------------------------------------------- public API
def complete(system: str, user: str, max_tokens: int = 800) -> LLMResult:
    """One blocking request. Returns the text and the token counts."""
    if settings.llm_provider == "openai":
        return _openai_complete(system, user, max_tokens)
    return _anthropic_complete(system, user, max_tokens)


def stream(system: str, user: str, max_tokens: int = 1000) -> Iterator[tuple[str, object]]:
    """Yield ("token", text) for every piece, then ("usage", (input_tokens, output_tokens))."""
    if settings.llm_provider == "openai":
        yield from _openai_stream(system, user, max_tokens)
    else:
        yield from _anthropic_stream(system, user, max_tokens)
