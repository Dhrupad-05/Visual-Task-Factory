"""Model adapter interfaces, mock adapter, env-gated frontier adapters, and cost estimation."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import os
from pathlib import Path
from typing import Protocol

import httpx

from vtf.eval.cache import DiskCache
from vtf.schemas import Task

DEFAULT_COST_PER_CALL_USD: dict[str, float] = {
    "openai": 0.005,
    "anthropic": 0.006,
    "google": 0.002,
}


class ModelAdapter(Protocol):
    """Minimal interface implemented by every multimodal model adapter."""

    def ask(self, image_path: Path, prompt: str) -> str:
        """Return the model's raw answer for an image and prompt."""


class MockModelAdapter:
    """Deterministic adapter for tests and local smoke runs."""

    def __init__(
        self,
        response: str | None = None,
        responses: list[str] | None = None,
    ) -> None:
        if response is None and not responses:
            raise ValueError("provide response or a non-empty responses list")
        if response is not None and responses is not None:
            raise ValueError("provide response or responses, not both")
        self._repeat_response = response
        self._responses = [] if response is not None else list(responses or [])
        self.calls = 0

    def ask(self, image_path: Path, prompt: str) -> str:
        """Read-check the image path and return the next configured response."""

        if not image_path.is_file():
            raise FileNotFoundError(image_path)
        if not prompt.strip():
            raise ValueError("prompt must not be blank")
        if self._repeat_response is None and self.calls >= len(self._responses):
            raise RuntimeError("mock response sequence exhausted")
        response = self._repeat_response if self._repeat_response is not None else self._responses[self.calls]
        self.calls += 1
        return response


def _encode_png_b64(image_path: Path) -> str:
    if not image_path.is_file():
        raise FileNotFoundError(image_path)
    return base64.b64encode(image_path.read_bytes()).decode("ascii")


class OpenAIAdapter:
    """Env-gated OpenAI multimodal chat-completions adapter."""

    provider = "openai"

    def __init__(
        self,
        *,
        model: str = "gpt-4o-mini",
        api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout_s: float = 30.0,
    ) -> None:
        key = api_key if api_key is not None else os.environ.get("OPENAI_API_KEY", "")
        if not key:
            raise RuntimeError("OPENAI_API_KEY is not set")
        self.model = model
        self.api_key = key
        self.client = httpx.Client(timeout=timeout_s, transport=transport)

    def ask(self, image_path: Path, prompt: str) -> str:
        b64 = _encode_png_b64(image_path)
        resp = self.client.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                        ],
                    }
                ],
                "temperature": 0.0,
            },
        )
        resp.raise_for_status()
        data = resp.json()
        return str(data["choices"][0]["message"]["content"])


class AnthropicAdapter:
    """Env-gated Anthropic Messages multimodal adapter."""

    provider = "anthropic"

    def __init__(
        self,
        *,
        model: str = "claude-3-5-haiku-latest",
        api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout_s: float = 30.0,
    ) -> None:
        key = api_key if api_key is not None else os.environ.get("ANTHROPIC_API_KEY", "")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")
        self.model = model
        self.api_key = key
        self.client = httpx.Client(timeout=timeout_s, transport=transport)

    def ask(self, image_path: Path, prompt: str) -> str:
        b64 = _encode_png_b64(image_path)
        resp = self.client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
            },
            json={
                "model": self.model,
                "max_tokens": 256,
                "temperature": 0.0,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {"type": "base64", "media_type": "image/png", "data": b64},
                            },
                            {"type": "text", "text": prompt},
                        ],
                    }
                ],
            },
        )
        resp.raise_for_status()
        data = resp.json()
        return str(data["content"][0]["text"])


class GoogleAdapter:
    """Env-gated Google Gemini multimodal adapter."""

    provider = "google"

    def __init__(
        self,
        *,
        model: str = "gemini-2.0-flash",
        api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout_s: float = 30.0,
    ) -> None:
        key = (
            api_key
            if api_key is not None
            else os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY", "")
        )
        if not key:
            raise RuntimeError("GOOGLE_API_KEY or GEMINI_API_KEY is not set")
        self.model = model
        self.api_key = key
        self.client = httpx.Client(timeout=timeout_s, transport=transport)

    def ask(self, image_path: Path, prompt: str) -> str:
        b64 = _encode_png_b64(image_path)
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        resp = self.client.post(
            url,
            headers={"x-goog-api-key": self.api_key},
            json={
                "contents": [
                    {
                        "parts": [
                            {"text": prompt},
                            {"inline_data": {"mime_type": "image/png", "data": b64}},
                        ]
                    }
                ],
                "generationConfig": {"temperature": 0.0},
            },
        )
        resp.raise_for_status()
        data = resp.json()
        return str(data["candidates"][0]["content"]["parts"][0]["text"])


def build_real_adapter(spec: str) -> tuple[ModelAdapter, str, float] | None:
    """Return ``(adapter, model_name, est_cost_per_call)`` if its env key exists, else ``None``."""

    normalized = spec.strip().lower()
    if normalized.startswith("openai") or normalized.startswith("gpt"):
        if not os.environ.get("OPENAI_API_KEY"):
            return None
        model = spec.split(":", 1)[1] if ":" in spec else (spec if normalized.startswith("gpt") else "gpt-4o-mini")
        return OpenAIAdapter(model=model), model, DEFAULT_COST_PER_CALL_USD["openai"]
    if normalized.startswith("anthropic") or normalized.startswith("claude"):
        if not os.environ.get("ANTHROPIC_API_KEY"):
            return None
        model = spec.split(":", 1)[1] if ":" in spec else (spec if normalized.startswith("claude") else "claude-3-5-haiku-latest")
        return AnthropicAdapter(model=model), model, DEFAULT_COST_PER_CALL_USD["anthropic"]
    if normalized.startswith("google") or normalized.startswith("gemini"):
        if not (os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")):
            return None
        model = spec.split(":", 1)[1] if ":" in spec else (spec if normalized.startswith("gemini") else "gemini-2.0-flash")
        return GoogleAdapter(model=model), model, DEFAULT_COST_PER_CALL_USD["google"]
    raise ValueError(f"unsupported model specification: {spec}")


@dataclass(frozen=True)
class CostEstimate:
    """Dry-run cost estimate accounting for cached entries."""

    model: str
    total_tasks: int
    cached_hits: int
    uncached_calls: int
    cost_per_call_usd: float
    estimated_usd: float


def format_prompt(question: str) -> str:
    """Standard strict evaluation prompt."""

    return f"Answer: <value>\nQuestion: {question}"


def estimate_run_cost(
    tasks: list[Task],
    models: list[tuple[str, float]],
    cache: DiskCache,
) -> list[CostEstimate]:
    """Estimate uncached API call count and USD spend before running models."""

    estimates: list[CostEstimate] = []
    for model_name, cost_per_call in models:
        hits = 0
        for task in tasks:
            if task.image_path.is_file() and cache.get(model_name, format_prompt(task.question), task.image_path) is not None:
                hits += 1
        uncached = len(tasks) - hits
        estimates.append(
            CostEstimate(
                model=model_name,
                total_tasks=len(tasks),
                cached_hits=hits,
                uncached_calls=uncached,
                cost_per_call_usd=cost_per_call,
                estimated_usd=round(uncached * cost_per_call, 4),
            )
        )
    return estimates
