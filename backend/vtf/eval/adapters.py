"""Structured multimodal provider adapters and safe provider error handling."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import time
from typing import Callable, Protocol

import httpx

from vtf.eval.cache import DiskCache
from vtf.eval.schemas import Provider
from vtf.provider_credentials import CredentialStore, resolve_provider_credential
from vtf.schemas import Task

DEFAULT_COST_PER_CALL_USD: dict[str, float] = {"openai": 0.005, "anthropic": 0.006, "google": 0.002}
GROQ_INPUT_USD_PER_MILLION_TOKENS = 0.80
GROQ_OUTPUT_USD_PER_MILLION_TOKENS = 4.00
GROQ_IMAGE_INPUT_TOKENS = 2048
GROQ_MAX_COMPLETION_TOKENS = 256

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
    "groq": frozenset({"qwen/qwen3.8-27b"}),
}


class ProviderCallError(RuntimeError):
    """Sanitized provider failure with a stable category and retry policy."""

    retryable = False

    def __init__(
        self,
        message: str,
        *,
        provider: str,
        model: str,
        status_code: int | None = None,
        provider_code: str | None = None,
        provider_message: str | None = None,
    ) -> None:
        self.provider = provider
        self.model = model
        self.status_code = status_code
        self.provider_code = _sanitize_diagnostic(provider_code, limit=120) if provider_code else None
        self.provider_message = _sanitize_diagnostic(provider_message, limit=500) if provider_message else None
        details = []
        if status_code is not None:
            details.append(f"HTTP {status_code}")
        if self.provider_code:
            details.append(f"{self.provider_code}")
        if self.provider_message:
            details.append(self.provider_message)
        super().__init__(_sanitize_diagnostic(message, limit=500) + (f" ({'; '.join(details)})" if details else ""))


def _sanitize_diagnostic(value: str, *, limit: int = 500, secrets: tuple[str, ...] = ()) -> str:
    """Keep concise provider diagnostics while stripping credential material."""
    text = value
    text = re.sub(r"(?i)\bBearer\s+[^\s,;]+", "Bearer [REDACTED]", text)
    text = re.sub(
        r'''(?i)(["']?(?:authorization|x-goog-api-key|x-api-key|api[_ -]?key|access[_ -]?token|refresh[_ -]?token|client[_ -]?secret|password|token|secret)["']?\s*:\s*)("[^"]*"|'[^']*'|[^,\s}]+)''',
        r'\1"[REDACTED]"',
        text,
    )
    text = re.sub(r"(?i)(x-api-key|api[_ -]?key|authorization)\s*[:=]\s*[^\s,;]+", r"\1=[REDACTED]", text)
    text = re.sub(r"\b(?:sk-[A-Za-z0-9_-]{8,}|AIza[A-Za-z0-9_-]{12,})\b", "[REDACTED]", text)
    text = re.sub(r"(?i)\bsecret-[A-Za-z0-9_-]{4,}\b", "[REDACTED]", text)
    for name, secret in os.environ.items():
        if (name.endswith("API_KEY") or name.endswith("TOKEN")) and len(secret) >= 6:
            text = text.replace(secret, "[REDACTED]")
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[REDACTED]")
    return " ".join(text.split())[:limit]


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

    def __init__(self, message: str, *, provider: str, model: str, status_code: int = 429, retry_after_s: float | None = None, provider_code: str | None = None, provider_message: str | None = None) -> None:
        super().__init__(message, provider=provider, model=model, status_code=status_code, provider_code=provider_code, provider_message=provider_message)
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


def _safe_provider_error(response: httpx.Response, *, provider: str, model: str, secrets: tuple[str, ...] = ()) -> ProviderCallError:
    status = response.status_code
    provider_code: str | None = None
    provider_code_priority = 0
    provider_message: str | None = None
    parse_succeeded = False
    parse_exception: str | None = None
    body_bytes = response.content
    body_length = len(body_bytes)
    content_type = _sanitize_diagnostic(response.headers.get("Content-Type", "(missing)"), limit=80, secrets=secrets)
    try:
        body = response.json()
        parse_succeeded = True
        # Google REST errors normally use {"error": {"code", "message", "status"}}.
        # Gateways may wrap that object in another error or a details list. Only
        # inspect known diagnostic fields; never persist or return the raw body.
        pending: list[object] = []
        if isinstance(body, dict):
            root_error = body.get("error")
            pending.append(root_error if root_error is not None else body.get("details", body))
        elif isinstance(body, list):
            pending.append(body)
        visited = 0
        while pending and visited < 20:
            current = pending.pop(0)
            visited += 1
            if isinstance(current, list):
                pending.extend(current[:20])
                continue
            if not isinstance(current, dict):
                if isinstance(current, str) and provider_message is None:
                    provider_message = current
                continue
            status_value = current.get("status")
            reason_value = current.get("reason")
            code_value = current.get("code")
            code = status_value or reason_value or code_value
            message = current.get("message")
            priority = 3 if isinstance(status_value, str) or isinstance(reason_value, str) else 2 if isinstance(code_value, str) else 1
            if isinstance(code, (str, int)) and not isinstance(code, bool) and priority > provider_code_priority:
                provider_code = str(code)
                provider_code_priority = priority
            if provider_message is None and isinstance(message, str):
                provider_message = message
            for key in ("error", "details"):
                nested = current.get(key)
                if isinstance(nested, (dict, list)):
                    pending.append(nested)
        blob = json.dumps(body, ensure_ascii=True).lower()[:4000]
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
        blob = ""
        parse_exception = type(exc).__name__
    except Exception as exc:
        # Keep unexpected parser failures diagnosable without preserving the
        # exception text, which can contain response content.
        blob = ""
        parse_exception = type(exc).__name__
    if provider_code:
        provider_code = _sanitize_diagnostic(provider_code, limit=120, secrets=secrets)
    details_recognized = bool(provider_code or provider_message)
    excerpt = ""
    if not parse_succeeded or not details_recognized:
        # Sanitize before truncating so credentials that straddle an excerpt
        # boundary cannot leak as a partial token.
        excerpt_text = body_bytes.decode("utf-8", errors="replace")
        excerpt = _sanitize_diagnostic(excerpt_text, limit=180, secrets=secrets)
        if not excerpt:
            excerpt = "(empty body)"
    if provider_message:
        provider_message = _sanitize_diagnostic(provider_message, limit=220, secrets=secrets)
    elif provider_code:
        provider_message = "provider error message unavailable"
    elif not parse_succeeded:
        provider_message = "provider response error details could not be parsed"
    else:
        provider_message = "provider response JSON error structure was not recognized"
    parse_detail = "JSON parsed" if parse_succeeded else f"JSON parse failed ({parse_exception or 'unknown error'})"
    response_diagnostic = f"Content-Type={content_type}; body_length={body_length}; {parse_detail}"
    if excerpt:
        response_diagnostic += f"; excerpt={excerpt}"
    provider_message = _sanitize_diagnostic(f"{provider_message} [{response_diagnostic}]", limit=500, secrets=secrets)
    common = {"provider": provider, "model": model, "status_code": status}
    if status in (401, 403):
        return AuthenticationError("provider authentication failed", provider_code=provider_code, provider_message=provider_message, **common)
    if status == 404 or any(word in blob for word in ("model_not_found", "unknown model", "does not exist")):
        return InvalidModelError("provider rejected the model identifier", provider_code=provider_code, provider_message=provider_message, **common)
    if any(word in blob for word in ("image", "vision", "multimodal")) and any(
        word in blob for word in ("unsupported", "not support", "cannot", "invalid")
    ):
        return UnsupportedImageError("model or request does not support this image input", provider_code=provider_code, provider_message=provider_message, **common)
    if status == 429:
        retry_after = response.headers.get("Retry-After")
        try:
            retry_after_s = min(60.0, max(0.0, float(retry_after))) if retry_after is not None else None
        except ValueError:
            retry_after_s = None
        return RateLimitError("provider rate limit reached", retry_after_s=retry_after_s, provider_code=provider_code, provider_message=provider_message, **common)
    if status == 408:
        return ProviderTimeoutError("provider request timed out", provider_code=provider_code, provider_message=provider_message, **common)
    if status in {500, 502, 503, 504}:
        return TransientServerError("provider server error", provider_code=provider_code, provider_message=provider_message, **common)
    if 400 <= status < 500:
        return InvalidRequestError("provider rejected the request", provider_code=provider_code, provider_message=provider_message, **common)
    if status >= 500:
        return ProviderCallError("provider request failed", provider_code=provider_code, provider_message=provider_message, **common)
    # A provider code still helps when its body is missing or malformed.
    fallback = "provider request failed"
    if provider_code and not provider_message:
        fallback = f"provider request failed ({provider_code})"
    return ProviderCallError(fallback, provider_code=provider_code, provider_message=provider_message, **common)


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
            sensitive = tuple(
                value.removeprefix("Bearer ") if name.lower() == "authorization" else value
                for name, value in headers.items()
                if name.lower() in {"authorization", "x-api-key", "x-goog-api-key"}
            )
            raise _safe_provider_error(response, provider=self.provider, model=self.model, secrets=sensitive)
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


class GroqAdapter(_HttpAdapter):
    """Groq OpenAI-compatible Chat Completions adapter with image support."""

    provider = "groq"
    endpoint = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, *, model: str = "qwen/qwen3.8-27b", api_key: str | None = None, transport: httpx.BaseTransport | None = None, timeout_s: float = 30.0) -> None:
        super().__init__(model=model, api_key=api_key, env_key="GROQ_API_KEY", transport=transport, timeout_s=timeout_s)

    def ask_structured(self, image_path: Path, prompt: str) -> ProviderResponse:
        b64 = _encode_png_b64(image_path)
        data, latency, request_id = self._post(
            self.endpoint,
            headers={"Authorization": f"Bearer {self.api_key}"},
            payload={"model": self.model, "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
            ]}], "temperature": 0.0, "max_completion_tokens": GROQ_MAX_COMPLETION_TOKENS},
        )
        try:
            text = data["choices"][0]["message"]["content"]  # type: ignore[index]
            if not isinstance(text, str):
                raise TypeError
        except (KeyError, IndexError, TypeError):
            raise self._malformed("Groq returned no text completion") from None
        usage = data.get("usage")
        return ProviderResponse(text, self.provider, self.model, _usage_count(usage, "prompt_tokens", "input_tokens"), _usage_count(usage, "completion_tokens", "output_tokens"), latency, request_id)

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


def build_real_adapter(spec: str, *, credential_store: CredentialStore | None = None) -> tuple[ModelAdapter, str, float] | None:
    """Build an adapter using a website credential, then environment fallback."""

    provider, model = parse_model_spec(spec)
    api_key, _source = resolve_provider_credential(provider, credential_store)
    if not api_key:
        return None
    adapter_type = {"openai": OpenAIAdapter, "anthropic": AnthropicAdapter, "google": GoogleAdapter, "groq": GroqAdapter}[provider]
    # The experiment service uses a task-specific token-priced Groq estimate.
    # This upper-context fallback keeps legacy CLI budgeting conservative.
    cost = DEFAULT_COST_PER_CALL_USD[provider] if provider in DEFAULT_COST_PER_CALL_USD else groq_max_context_cost_usd()
    return adapter_type(model=model, api_key=api_key), model, cost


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


def estimate_groq_call_cost_usd(prompt: str, *, image_count: int = 1) -> float:
    """Conservative token-price estimate; UTF-8 bytes bound text token count."""
    text_token_bound = len(prompt.encode("utf-8"))
    input_tokens = text_token_bound + image_count * GROQ_IMAGE_INPUT_TOKENS
    return (input_tokens * GROQ_INPUT_USD_PER_MILLION_TOKENS + GROQ_MAX_COMPLETION_TOKENS * GROQ_OUTPUT_USD_PER_MILLION_TOKENS) / 1_000_000


def groq_max_context_cost_usd() -> float:
    """Upper bound for one Groq call at Qwen's documented 131,072 context."""
    return (131_072 * GROQ_INPUT_USD_PER_MILLION_TOKENS + GROQ_MAX_COMPLETION_TOKENS * GROQ_OUTPUT_USD_PER_MILLION_TOKENS) / 1_000_000


def estimate_run_cost(tasks: list[Task], models: list[tuple[str, float]], cache: DiskCache, *, task_cost_estimators: dict[str, Callable[[Task], float]] | None = None) -> list[CostEstimate]:
    estimates: list[CostEstimate] = []
    for model_name, cost_per_call in models:
        prompt_by_task = {task.task_id: format_prompt(task.question) for task in tasks}
        hits = 0
        uncached_tasks = []
        for task in tasks:
            cached = task.image_path.is_file() and cache.get(model_name, prompt_by_task[task.task_id], task.image_path) is not None
            if cached:
                hits += 1
            else:
                uncached_tasks.append(task)
        estimator = (task_cost_estimators or {}).get(model_name)
        per_task = [estimator(task) for task in uncached_tasks] if estimator else []
        estimated = sum(per_task) if estimator else len(uncached_tasks) * cost_per_call
        average = (estimated / len(uncached_tasks)) if estimator and uncached_tasks else cost_per_call
        reported_estimate = math.ceil(estimated * 10_000) / 10_000 if estimator else round(estimated, 4)
        estimates.append(CostEstimate(model_name, len(tasks), hits, len(uncached_tasks), average, reported_estimate))
    return estimates
