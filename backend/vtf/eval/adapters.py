"""Structured multimodal provider adapters and safe provider error handling."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import os
from pathlib import Path
import time
from typing import Protocol

import httpx

from vtf.eval.cache import DiskCache
from vtf.eval.schemas import Provider
from vtf.schemas import Task

DEFAULT_COST_PER_CALL_USD: dict[str, float] = {"openai": 0.005, "anthropic": 0.006, "google": 0.002}

# Exact allowlist: a configured key or provider-like model prefix alone does
# not demonstrate that a model is real or accepts image input.
MODEL_CAPABILITIES: dict[str, frozenset[str]] = {
    "openai": frozenset({
        "gpt-4o", "gpt-4o-2024-05-13", "gpt-4o-2024-08-06", "gpt-4o-2024-11-20",
        "gpt-4o-mini", "gpt-4o-mini-2024-07-18", "gpt-4.1", "gpt-4.1-mini",
        "gpt-4.1-nano", "gpt-4-turbo", "gpt-4-turbo-2024-04-09",
    }),
    "anthropic": frozenset({
        "claude-3-5-haiku-latest", "claude-3-5-haiku-20241022",
        "claude-3-5-sonnet-latest", "claude-3-5-sonnet-20241022",
        "claude-3-7-sonnet-latest", "claude-3-7-sonnet-20250219",
        "claude-sonnet-4-20250514", "claude-opus-4-20250514",
    }),
    "google": frozenset({
        "gemini-2.0-flash", "gemini-2.0-flash-001", "gemini-2.0-flash-lite",
        "gemini-2.5-flash", "gemini-2.5-pro", "gemini-1.5-flash", "gemini-1.5-pro",
    }),
}


class ProviderCallError(RuntimeError):
    """Sanitized provider failure with a stable category and retry policy."""

    retryable = False

    def __init__(self, message: str, *, provider: str, model: str, status_code: int | None = None) -> None:
        super().__init__(message[:500])
        self.provider = provider
        self.model = model
        self.status_code = status_code


class AuthenticationError(ProviderCallError):
    pass


class InvalidModelError(ProviderCallError):
    pass


class UnsupportedImageError(ProviderCallError):
    pass


class InvalidRequestError(ProviderCallError):
    pass


class MalformedResponseError(ProviderCallError):
    pass


class RateLimitError(ProviderCallError):
    retryable = True

    def __init__(self, message: str, *, provider: str, model: str, status_code: int = 429, retry_after_s: float | None = None) -> None:
        super().__init__(message, provider=provider, model=model, status_code=status_code)
        self.retry_after_s = retry_after_s


class TransientServerError(ProviderCallError):
    retryable = True


class ProviderTimeoutError(ProviderCallError):
    retryable = True


class TransientProviderError(ProviderCallError):
    """Explicit retryable error for adapters/tests without an HTTP status."""

    retryable = True


@dataclass(frozen=True)
class ProviderResponse:
    """Provider output normalized without assuming uniform usage metadata."""

    text: str
    provider: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None
    request_id: str | None = None


@dataclass(frozen=True)
class ModelCapability:
    provider: Provider
    model: str
    supports_image_input: bool


def validate_provider_model(provider: str, model: str) -> ModelCapability:
    """Validate provider and exact model identifier against image capabilities."""

    if provider not in MODEL_CAPABILITIES:
        raise ValueError(f"unsupported provider: {provider}")
    if not isinstance(model, str) or not model.strip() or model != model.strip():
        raise ValueError("model identifier must be non-empty and have no surrounding whitespace")
    if model not in MODEL_CAPABILITIES[provider]:
        raise ValueError(f"unsupported {provider} image-capable model: {model}")
    return ModelCapability(provider=provider, model=model, supports_image_input=True)  # type: ignore[arg-type]


class ModelAdapter(Protocol):
    provider: str
    model: str

    def ask(self, image_path: Path, prompt: str) -> str: ...
    def ask_structured(self, image_path: Path, prompt: str) -> ProviderResponse: ...


class MockModelAdapter:
    """Deterministic local adapter with the same structured response contract."""

    provider = "mock"
    model = "mock"

    def __init__(self, response: str | None = None, responses: list[str] | None = None) -> None:
        if response is None and not responses:
            raise ValueError("provide response or a non-empty responses list")
        if response is not None and responses is not None:
            raise ValueError("provide response or responses, not both")
        self._repeat_response = response
        self._responses = [] if response is not None else list(responses or [])
        self.calls = 0

    def ask(self, image_path: Path, prompt: str) -> str:
        return self.ask_structured(image_path, prompt).text

    def ask_structured(self, image_path: Path, prompt: str) -> ProviderResponse:
        if not image_path.is_file():
            raise FileNotFoundError(image_path)
        if not prompt.strip():
            raise ValueError("prompt must not be blank")
        if self._repeat_response is None and self.calls >= len(self._responses):
            raise RuntimeError("mock response sequence exhausted")
        response = self._repeat_response if self._repeat_response is not None else self._responses[self.calls]
        self.calls += 1
        return ProviderResponse(text=response, provider=self.provider, model=self.model)


def _encode_png_b64(image_path: Path) -> str:
    if not image_path.is_file():
        raise FileNotFoundError(image_path)
    return base64.b64encode(image_path.read_bytes()).decode("ascii")


def _usage_count(usage: object, *keys: str) -> int | None:
    if not isinstance(usage, dict):
        return None
    for key in keys:
        value = usage.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    return None


def _safe_provider_error(response: httpx.Response, *, provider: str, model: str) -> ProviderCallError:
    status = response.status_code
    # Raw provider bodies are never propagated; they may echo request secrets.
    try:
        body = response.json()
        blob = json.dumps(body, ensure_ascii=True).lower()[:4000]
    except Exception:
        blob = ""
    common = {"provider": provider, "model": model, "status_code": status}
    if status in (401, 403):
        return AuthenticationError("provider authentication failed", **common)
    if status == 404 or any(word in blob for word in ("model_not_found", "unknown model", "does not exist")):
        return InvalidModelError("provider rejected the model identifier", **common)
    if any(word in blob for word in ("image", "vision", "multimodal")) and any(
        word in blob for word in ("unsupported", "not support", "cannot", "invalid")
    ):
        return UnsupportedImageError("model or request does not support this image input", **common)
    if status == 429:
        retry_after = response.headers.get("Retry-After")
        try:
            retry_after_s = min(60.0, max(0.0, float(retry_after))) if retry_after is not None else None
        except ValueError:
            retry_after_s = None
        return RateLimitError("provider rate limit reached", retry_after_s=retry_after_s, **common)
    if status == 408:
        return ProviderTimeoutError("provider request timed out", **common)
    if status in {500, 502, 503, 504}:
        return TransientServerError("provider server error", **common)
    if 400 <= status < 500:
        return InvalidRequestError("provider rejected the request", **common)
    if status >= 500:
        return ProviderCallError("provider request failed", **common)
    return ProviderCallError("provider request failed", **common)


class _HttpAdapter:
    provider: str
    model: str
    api_key: str

    def __init__(self, *, model: str, api_key: str | None, env_key: str, transport: httpx.BaseTransport | None, timeout_s: float) -> None:
        validate_provider_model(self.provider, model)
        key = api_key if api_key is not None else os.environ.get(env_key, "")
        if not key:
            raise RuntimeError(f"{env_key} is not set")
        self.model = model
        self.api_key = key
        self.client = httpx.Client(timeout=timeout_s, transport=transport)

    def _post(self, url: str, *, headers: dict[str, str], payload: dict[str, object]) -> tuple[dict[str, object], int, str | None]:
        started = time.perf_counter()
        try:
            response = self.client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("provider request timed out", provider=self.provider, model=self.model) from exc
        except httpx.TransportError as exc:
            raise TransientProviderError("provider transport error", provider=self.provider, model=self.model) from exc
        latency = max(0, round((time.perf_counter() - started) * 1000))
        if response.status_code >= 400:
            raise _safe_provider_error(response, provider=self.provider, model=self.model)
        try:
            data = response.json()
        except ValueError as exc:
            raise MalformedResponseError("provider returned malformed JSON", provider=self.provider, model=self.model, status_code=response.status_code) from exc
        if not isinstance(data, dict):
            raise MalformedResponseError("provider returned an unexpected response shape", provider=self.provider, model=self.model, status_code=response.status_code)
        request_id = response.headers.get("request-id") or response.headers.get("x-request-id")
        return data, latency, request_id

    def _malformed(self, message: str) -> MalformedResponseError:
        return MalformedResponseError(message, provider=self.provider, model=self.model)


class OpenAIAdapter(_HttpAdapter):
    """OpenAI Chat Completions adapter with image payload and usage parsing."""

    provider = "openai"

    def __init__(self, *, model: str = "gpt-4o-mini", api_key: str | None = None, transport: httpx.BaseTransport | None = None, timeout_s: float = 30.0) -> None:
        super().__init__(model=model, api_key=api_key, env_key="OPENAI_API_KEY", transport=transport, timeout_s=timeout_s)

    def ask_structured(self, image_path: Path, prompt: str) -> ProviderResponse:
        b64 = _encode_png_b64(image_path)
        data, latency, request_id = self._post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            payload={"model": self.model, "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
            ]}], "temperature": 0.0},
        )
        try:
            text = data["choices"][0]["message"]["content"]  # type: ignore[index]
            if not isinstance(text, str):
                raise TypeError
        except (KeyError, IndexError, TypeError):
            raise self._malformed("OpenAI returned no text completion") from None
        usage = data.get("usage")
        return ProviderResponse(text, self.provider, self.model, _usage_count(usage, "prompt_tokens", "input_tokens"), _usage_count(usage, "completion_tokens", "output_tokens"), latency, request_id)

    def ask(self, image_path: Path, prompt: str) -> str:
        return self.ask_structured(image_path, prompt).text


class AnthropicAdapter(_HttpAdapter):
    """Anthropic Messages adapter; usage uses input_tokens/output_tokens."""

    provider = "anthropic"

    def __init__(self, *, model: str = "claude-3-5-haiku-latest", api_key: str | None = None, transport: httpx.BaseTransport | None = None, timeout_s: float = 30.0) -> None:
        super().__init__(model=model, api_key=api_key, env_key="ANTHROPIC_API_KEY", transport=transport, timeout_s=timeout_s)

    def ask_structured(self, image_path: Path, prompt: str) -> ProviderResponse:
        b64 = _encode_png_b64(image_path)
        data, latency, request_id = self._post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
            payload={"model": self.model, "max_tokens": 256, "temperature": 0.0, "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
                {"type": "text", "text": prompt},
            ]}]},
        )
        try:
            blocks = data["content"]
            text = "".join(block["text"] for block in blocks if isinstance(block, dict) and block.get("type", "text") == "text")  # type: ignore[union-attr]
            if not text:
                raise TypeError
        except (KeyError, IndexError, TypeError):
            raise self._malformed("Anthropic returned no text message") from None
        usage = data.get("usage")
        return ProviderResponse(text, self.provider, self.model, _usage_count(usage, "input_tokens"), _usage_count(usage, "output_tokens"), latency, request_id)

    def ask(self, image_path: Path, prompt: str) -> str:
        return self.ask_structured(image_path, prompt).text


class GoogleAdapter(_HttpAdapter):
    """Gemini generateContent adapter; usage comes from usageMetadata."""

    provider = "google"

    def __init__(self, *, model: str = "gemini-2.0-flash", api_key: str | None = None, transport: httpx.BaseTransport | None = None, timeout_s: float = 30.0) -> None:
        validate_provider_model(self.provider, model)
        key = api_key if api_key is not None else os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("GOOGLE_API_KEY or GEMINI_API_KEY is not set")
        self.model = model
        self.api_key = key
        self.client = httpx.Client(timeout=timeout_s, transport=transport)

    def ask_structured(self, image_path: Path, prompt: str) -> ProviderResponse:
        b64 = _encode_png_b64(image_path)
        data, latency, request_id = self._post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            headers={"x-goog-api-key": self.api_key},
            payload={"contents": [{"parts": [{"text": prompt}, {"inline_data": {"mime_type": "image/png", "data": b64}}]}], "generationConfig": {"temperature": 0.0}},
        )
        try:
            candidates = data["candidates"]
            parts = candidates[0]["content"]["parts"]  # type: ignore[index]
            text = "".join(part["text"] for part in parts if isinstance(part, dict) and isinstance(part.get("text"), str))
            if not text:
                raise TypeError
        except (KeyError, IndexError, TypeError):
            raise self._malformed("Gemini returned no candidate text") from None
        usage = data.get("usageMetadata")
        return ProviderResponse(text, self.provider, self.model, _usage_count(usage, "promptTokenCount"), _usage_count(usage, "candidatesTokenCount"), latency, request_id)

    def ask(self, image_path: Path, prompt: str) -> str:
        return self.ask_structured(image_path, prompt).text


def parse_model_spec(spec: str) -> tuple[str, str]:
    """Parse provider:model or infer provider for a known model family prefix."""

    value = spec.strip()
    if ":" in value:
        provider, model = value.split(":", 1)
    elif value.startswith("gpt-"):
        provider, model = "openai", value
    elif value.startswith("claude-"):
        provider, model = "anthropic", value
    elif value.startswith("gemini-"):
        provider, model = "google", value
    else:
        raise ValueError(f"unsupported model specification: {spec}")
    provider = provider.lower()
    if provider not in MODEL_CAPABILITIES:
        raise ValueError(f"unsupported provider: {provider}")
    validate_provider_model(provider, model)
    return provider, model


def build_real_adapter(spec: str) -> tuple[ModelAdapter, str, float] | None:
    """Build a validated adapter when its server-side environment key exists."""

    provider, model = parse_model_spec(spec)
    key_names = {"openai": ("OPENAI_API_KEY",), "anthropic": ("ANTHROPIC_API_KEY",), "google": ("GOOGLE_API_KEY", "GEMINI_API_KEY")}
    if not any(os.environ.get(key) for key in key_names[provider]):
        return None
    adapter_type = {"openai": OpenAIAdapter, "anthropic": AnthropicAdapter, "google": GoogleAdapter}[provider]
    return adapter_type(model=model), model, DEFAULT_COST_PER_CALL_USD[provider]


@dataclass(frozen=True)
class CostEstimate:
    """Fixed-price planning estimate, never a guaranteed final charge."""

    model: str
    total_tasks: int
    cached_hits: int
    uncached_calls: int
    cost_per_call_usd: float
    estimated_usd: float
    estimate_is_guaranteed: bool = False


def format_prompt(question: str) -> str:
    return f"Answer: <value>\nQuestion: {question}"


def estimate_run_cost(tasks: list[Task], models: list[tuple[str, float]], cache: DiskCache) -> list[CostEstimate]:
    estimates: list[CostEstimate] = []
    for model_name, cost_per_call in models:
        hits = sum(1 for task in tasks if task.image_path.is_file() and cache.get(model_name, format_prompt(task.question), task.image_path) is not None)
        uncached = len(tasks) - hits
        estimates.append(CostEstimate(model_name, len(tasks), hits, uncached, cost_per_call, round(uncached * cost_per_call, 4)))
    return estimates
