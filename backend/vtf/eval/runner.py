"""Resilient async evaluation with structured per-call outcomes."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import random
import time
from pathlib import Path
from collections.abc import Awaitable, Callable

from vtf.eval.adapters import (
    ModelAdapter,
    ProviderCallError,
    ProviderResponse,
    format_prompt,
)
from vtf.eval.budget import Budget, BudgetExceeded
from vtf.eval.cache import DiskCache
from vtf.eval.scorer import ScoreResult, score_task
from vtf.schemas import Task


@dataclass(frozen=True)
class EvaluationResponse:
    """Provider text plus usage, latency, identity, and cache provenance."""

    raw_text: str
    cached: bool
    provider: str = "unknown"
    model: str = "unknown"
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None
    request_id: str | None = None
    attempts: int = 1
    retryable_errors: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvaluationOutcome:
    """Terminal record for one task/model call, successful or failed."""

    task_id: str
    model: str
    response: EvaluationResponse | None
    score: ScoreResult | None
    error_type: str | None
    error_message: str | None
    attempts: int
    retryable_errors: tuple[str, ...] = ()
    latency_ms: int | None = None
    skipped_budget: bool = False

    @property
    def succeeded(self) -> bool:
        return self.response is not None and self.score is not None


@dataclass(frozen=True)
class EvaluationRun:
    """Scored legacy-compatible summary plus complete structured outcomes."""

    scores: list[ScoreResult]
    api_calls: int
    cache_hits: int
    outcomes: list[EvaluationOutcome]


class EvaluationRunner:
    """Run one adapter while isolating task failures and respecting budgets."""

    def __init__(
        self,
        *,
        adapter: ModelAdapter,
        model_name: str,
        cache: DiskCache,
        budget: Budget | None = None,
        max_concurrency: int = 1,
        retries: int = 2,
        cost_per_call_usd: float = 0.0,
        cost_estimator: Callable[[Path, str], float] | None = None,
        base_backoff_s: float = 0.1,
        max_backoff_s: float = 30.0,
        require_answer_prefix: bool = False,
        semaphore: asyncio.Semaphore | None = None,
        outcome_callback: Callable[[EvaluationOutcome], Awaitable[None] | None] | None = None,
    ) -> None:
        if max_concurrency < 1 or retries < 0:
            raise ValueError("max_concurrency must be positive and retries non-negative")
        if cost_per_call_usd < 0 or base_backoff_s < 0 or max_backoff_s < 0:
            raise ValueError("cost and backoff values must be non-negative")
        self.adapter = adapter
        self.model_name = model_name
        self.cache = cache
        self.budget = budget
        self.semaphore = semaphore or asyncio.Semaphore(max_concurrency)
        self.retries = retries
        self.cost_per_call_usd = cost_per_call_usd
        self.cost_estimator = cost_estimator
        self.base_backoff_s = base_backoff_s
        self.max_backoff_s = max_backoff_s
        self.require_answer_prefix = require_answer_prefix
        self.outcome_callback = outcome_callback

    @staticmethod
    def _safe_error(error: Exception) -> tuple[str, str]:
        if isinstance(error, ProviderCallError):
            return type(error).__name__, str(error)
        if isinstance(error, BudgetExceeded):
            return "BudgetExceeded", str(error)
        if isinstance(error, FileNotFoundError):
            return "FileNotFoundError", "task image is unavailable"
        # Unknown exceptions can contain request headers or credential-bearing
        # URLs. Persist a category, not arbitrary exception text.
        return type(error).__name__, "evaluation call failed"

    async def evaluate_one(self, image_path: Path, question: str) -> EvaluationResponse:
        """Evaluate once logically, retrying only explicitly transient failures."""

        prompt = format_prompt(question)
        cached = self.cache.get_record(self.model_name, prompt, image_path)
        if cached is not None:
            return self._cached_response(cached)
        async with self.semaphore:
            cached = self.cache.get_record(self.model_name, prompt, image_path)
            if cached is not None:
                return self._cached_response(cached)
            retryable_errors: list[str] = []
            for attempt_index in range(self.retries + 1):
                started = time.perf_counter()
                try:
                    if self.budget is not None:
                        call_cost = self.cost_estimator(image_path, prompt) if self.cost_estimator else self.cost_per_call_usd
                        self.budget.reserve(cost_usd=call_cost)
                    ask_structured = getattr(self.adapter, "ask_structured", None)
                    if callable(ask_structured):
                        provider_response = await asyncio.to_thread(ask_structured, image_path, prompt)
                    else:
                        # Compatibility for existing third-party/test adapters.
                        raw = await asyncio.to_thread(self.adapter.ask, image_path, prompt)
                        provider_response = ProviderResponse(
                            text=raw,
                            provider=getattr(self.adapter, "provider", "unknown"),
                            model=getattr(self.adapter, "model", self.model_name),
                        )
                    latency = provider_response.latency_ms
                    if latency is None:
                        latency = max(0, round((time.perf_counter() - started) * 1000))
                    self.cache.put_record(self.model_name, prompt, image_path, {
                        "raw_text": provider_response.text,
                        "provider": provider_response.provider,
                        "model": provider_response.model,
                        "input_tokens": provider_response.input_tokens,
                        "output_tokens": provider_response.output_tokens,
                        "latency_ms": latency,
                        "request_id": provider_response.request_id,
                        "attempts": attempt_index + 1,
                        "retryable_errors": retryable_errors,
                    })
                    return EvaluationResponse(
                        raw_text=provider_response.text,
                        cached=False,
                        provider=provider_response.provider,
                        model=provider_response.model,
                        input_tokens=provider_response.input_tokens,
                        output_tokens=provider_response.output_tokens,
                        latency_ms=latency,
                        request_id=provider_response.request_id,
                        attempts=attempt_index + 1,
                        retryable_errors=tuple(retryable_errors),
                    )
                except Exception as error:
                    if not getattr(error, "retryable", False) or attempt_index >= self.retries:
                        try:
                            error.attempts = attempt_index if isinstance(error, BudgetExceeded) else attempt_index + 1
                            error.retryable_errors = tuple(retryable_errors)
                        except Exception:
                            pass
                        raise
                    category = type(error).__name__
                    retryable_errors.append(category)
                    retry_after = getattr(error, "retry_after_s", None)
                    ceiling = min(self.max_backoff_s, self.base_backoff_s * (2**attempt_index))
                    delay = min(self.max_backoff_s, max(0.0, float(retry_after))) if retry_after is not None else random.uniform(ceiling * 0.5, ceiling)
                    if delay > 0:
                        await asyncio.sleep(delay)
            raise RuntimeError("unreachable")

    def _cached_response(self, record: dict[str, object]) -> EvaluationResponse:
        retries = record.get("retryable_errors", [])
        return EvaluationResponse(
            raw_text=str(record["raw_text"]),
            cached=True,
            provider=str(record.get("provider", getattr(self.adapter, "provider", "unknown"))),
            model=str(record.get("model", self.model_name)),
            input_tokens=record.get("input_tokens") if isinstance(record.get("input_tokens"), int) else None,
            output_tokens=record.get("output_tokens") if isinstance(record.get("output_tokens"), int) else None,
            latency_ms=record.get("latency_ms") if isinstance(record.get("latency_ms"), int) else None,
            request_id=record.get("request_id") if isinstance(record.get("request_id"), str) else None,
            attempts=record.get("attempts") if isinstance(record.get("attempts"), int) else 0,
            retryable_errors=tuple(retries) if isinstance(retries, list) else (),
        )

    async def _evaluate_task(self, task: Task) -> EvaluationOutcome:
        started = time.perf_counter()
        try:
            response = await self.evaluate_one(task.image_path, task.question)
            score = score_task(task, response.raw_text, require_answer_prefix=self.require_answer_prefix)
            return EvaluationOutcome(
                task_id=task.task_id,
                model=self.model_name,
                response=response,
                score=score,
                error_type=None,
                error_message=None,
                attempts=response.attempts,
                retryable_errors=response.retryable_errors,
                latency_ms=response.latency_ms,
            )
        except Exception as error:
            error_type, safe_message = self._safe_error(error)
            skipped = isinstance(error, BudgetExceeded)
            return EvaluationOutcome(
                task_id=task.task_id,
                model=self.model_name,
                response=None,
                score=None,
                error_type=error_type,
                error_message=safe_message,
                attempts=int(getattr(error, "attempts", 0 if skipped else 1)),
                retryable_errors=tuple(getattr(error, "retryable_errors", ())),
                latency_ms=max(0, round((time.perf_counter() - started) * 1000)),
                skipped_budget=skipped,
            )

    async def evaluate(self, tasks: list[Task]) -> EvaluationRun:
        """Evaluate all tasks independently and return successes plus failures."""

        async def evaluate_and_report(task: Task) -> EvaluationOutcome:
            outcome = await self._evaluate_task(task)
            if self.outcome_callback is not None:
                callback_result = self.outcome_callback(outcome)
                if asyncio.iscoroutine(callback_result):
                    await callback_result
            return outcome

        outcomes = await asyncio.gather(*(evaluate_and_report(task) for task in tasks))
        # Keep legacy score alignment for existing bench/reporting callers.
        # Failed calls use explicit outcomes and a neutral format-failure slot.
        scores = [
            outcome.score if outcome.score is not None else ScoreResult(False, True, None, "")
            for outcome in outcomes
        ]
        return EvaluationRun(
            scores=scores,
            api_calls=sum(
                item.attempts
                for item in outcomes
                if item.response is None or not item.response.cached
            ),
            cache_hits=sum(1 for item in outcomes if item.response is not None and item.response.cached),
            outcomes=list(outcomes),
        )


async def evaluate_multiple(
    runners: dict[str, EvaluationRunner],
    tasks: list[Task],
    *,
    max_concurrency: int,
) -> dict[str, EvaluationRun]:
    """Evaluate multiple models with one shared in-flight concurrency limit."""

    if max_concurrency < 1:
        raise ValueError("max_concurrency must be positive")
    shared = asyncio.Semaphore(max_concurrency)
    for runner in runners.values():
        runner.semaphore = shared
    names = list(runners)
    runs = await asyncio.gather(*(runners[name].evaluate(tasks) for name in names))
    return dict(zip(names, runs))
