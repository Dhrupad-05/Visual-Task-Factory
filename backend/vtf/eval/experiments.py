"""Prepare, execute, and recover persistent multimodel evaluation runs."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import tempfile
import uuid
from typing import Any, Callable

from pydantic import ValidationError

from vtf.eval.adapters import (
    DEFAULT_COST_PER_CALL_USD,
    GROQ_INPUT_USD_PER_MILLION_TOKENS,
    GROQ_OUTPUT_USD_PER_MILLION_TOKENS,
    MODEL_CAPABILITIES,
    ModelAdapter,
    build_real_adapter,
    estimate_run_cost,
    estimate_groq_call_cost_usd,
    format_prompt,
    validate_provider_model,
)
from vtf.eval.budget import Budget
from vtf.eval.cache import DiskCache
from vtf.eval.fingerprints import fingerprint_dataset, fingerprint_task_set
from vtf.eval.runner import EvaluationOutcome, EvaluationRunner
from vtf.eval.schemas import (
    AggregateMetrics,
    ExperimentRequest,
    ExperimentRun,
    ModelSelection,
    ProgressSummary,
    RetryInfo,
    SpendSummary,
    TaskRunResult,
)
from vtf.eval.storage import ExperimentStore
from vtf.schemas import Task


class ExperimentError(RuntimeError):
    """Safe experiment preparation or lifecycle error."""


class BudgetRejected(ExperimentError):
    """Raised before provider calls when a conservative estimate exceeds cap."""


class _RunCache(DiskCache):
    """Run-private cache that redacts credential-like model output before disk."""

    def put_record(self, model_name: str, prompt: str, image_path: Path, record: dict[str, object]) -> None:
        safe = dict(record)
        raw_text = safe.get("raw_text")
        if isinstance(raw_text, str):
            safe["raw_text"] = _redact(raw_text)
        super().put_record(model_name, prompt, image_path, safe)


def _now() -> datetime:
    return datetime.now(UTC)


def _redact(value: str) -> str:
    value = re.sub(r"(?i)\bBearer\s+\S+", "[REDACTED]", value)
    value = re.sub(r"\b(?:sk-[A-Za-z0-9_-]{12,}|AIza[A-Za-z0-9_-]{20,})\b", "[REDACTED]", value)
    for name, secret in os.environ.items():
        if name.endswith("API_KEY") and len(secret) >= 8:
            value = value.replace(secret, "[REDACTED]")
    return value[:2000]


class ExperimentService:
    """Orchestrate runs while keeping datasets and legacy benchmark files read-only."""

    def __init__(
        self,
        *,
        data_dir: Path,
        store: ExperimentStore,
        adapter_factory: Callable[[str], tuple[ModelAdapter, str, float] | None] = build_real_adapter,
        max_selected_tasks: int | None = None,
    ) -> None:
        self.data_dir = data_dir
        self.store = store
        self.adapter_factory = adapter_factory
        self.max_selected_tasks = max_selected_tasks

    def _resolve(self, request: ExperimentRequest) -> tuple[list[Task], str, str]:
        dataset_path = self.data_dir / "dataset.jsonl"
        if not dataset_path.is_file():
            raise ExperimentError("generated dataset is unavailable")
        tasks: list[Task] = []
        try:
            for line in dataset_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                fields = {key: value for key, value in row.items() if key in Task.model_fields}
                task = Task.model_validate(fields)
                if not task.image_path.is_file():
                    # Dataset exports may contain Windows paths even when the
                    # service runs on Linux. Normalize separators before looking
                    # up the image under this dataset's committed images folder.
                    image_name = task.image_path.as_posix().replace("\\", "/").rsplit("/", 1)[-1]
                    image_path = self.data_dir / "images" / image_name
                    if image_path.is_file():
                        task = task.model_copy(update={"image_path": image_path})
                tasks.append(task)
        except (OSError, json.JSONDecodeError, ValidationError, TypeError) as exc:
            raise ExperimentError("generated dataset is malformed") from exc
        selection = request.task_selection
        by_id = {task.task_id: task for task in tasks}
        if selection.mode == "ids":
            missing = [task_id for task_id in selection.task_ids or [] if task_id not in by_id]
            if missing:
                raise ExperimentError(f"unknown task IDs: {', '.join(missing[:10])}")
            selected = [by_id[task_id] for task_id in selection.task_ids or []]
            if selection.max_tasks is not None and len(selected) > selection.max_tasks:
                raise ExperimentError("selected task IDs exceed max_tasks")
        elif selection.mode == "filter":
            def matches(task: Task) -> bool:
                for key, expected in (selection.filters or {}).items():
                    actual: Any = task.skill if key == "skill" else task.difficulty.get(key.split(".")[-1])
                    candidates = expected if isinstance(expected, list) else [expected]
                    if str(actual) not in candidates:
                        return False
                return True
            matched = [task for task in tasks if matches(task)]
            selected = matched
            if selection.max_tasks is not None:
                selected = selected[: selection.max_tasks]
        else:
            selected = tasks[: selection.max_tasks] if selection.max_tasks is not None else tasks
        if self.max_selected_tasks is not None and len(selected) > self.max_selected_tasks:
            raise ExperimentError(f"selected tasks exceed max_tasks ({self.max_selected_tasks})")
        if not selected:
            raise ExperimentError("task selection resolved to no tasks")
        if any(not task.image_path.is_file() for task in selected):
            raise ExperimentError("selected task images are unavailable")
        try:
            data_fingerprint = fingerprint_dataset(dataset_path)
            task_fingerprint = fingerprint_task_set(selected)
        except (OSError, ValueError) as exc:
            raise ExperimentError("selected task inputs are incomplete or invalid") from exc
        return selected, data_fingerprint, task_fingerprint

    def _adapters(self, models: list[ModelSelection], timeout: float) -> list[tuple[ModelSelection, ModelAdapter, float]]:
        prepared: list[tuple[ModelSelection, ModelAdapter, float]] = []
        # Reject every unsupported model before constructing any HTTP client.
        try:
            for selection in models:
                validate_provider_model(selection.provider, selection.model)
        except ValueError as exc:
            raise ExperimentError(_redact(str(exc))) from None
        for selection in models:
            try:
                built = self.adapter_factory(f"{selection.provider}:{selection.model}")
            except (ValueError, RuntimeError) as exc:
                self._close(prepared)
                raise ExperimentError(_redact(str(exc))) from None
            if built is None:
                self._close(prepared)
                key_names = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "google": "GOOGLE_API_KEY or GEMINI_API_KEY", "groq": "GROQ_API_KEY"}
                raise ExperimentError(f"API key is not configured for {selection.provider} ({key_names[selection.provider]})")
            adapter, model, cost = built
            if model != selection.model or not (cost >= 0):
                self._close(prepared)
                raise ExperimentError("adapter configuration does not match the selected model")
            client = getattr(adapter, "client", None)
            if client is not None and hasattr(client, "timeout"):
                client.timeout = timeout
            prepared.append((selection, adapter, float(cost)))
        return prepared

    @staticmethod
    def _close(adapters: list[tuple[ModelSelection, ModelAdapter, float]]) -> None:
        for _, adapter, _ in adapters:
            client = getattr(adapter, "client", None)
            close = getattr(client, "close", None)
            if callable(close):
                close()

    def create_run(self, request: ExperimentRequest) -> ExperimentRun:
        """Validate inputs and persist a queued run without making provider calls."""
        tasks, dataset_hash, task_hash = self._resolve(request)
        adapters = self._adapters(request.models, request.timeout_seconds)
        try:
            run_id = f"run_{uuid.uuid4().hex}"
            estimates, estimate_total = self._estimate_resolved(
                tasks,
                request.models,
                run_id=run_id,
                cost_per_model={f"{item.provider}:{item.model}": cost for item, _, cost in adapters},
            )
            if estimate_total > request.max_spend_usd + 1e-12:
                raise BudgetRejected("estimated uncached spend exceeds max_spend_usd")
            now = _now()
            total = len(tasks) * len(adapters)
            run = ExperimentRun(
                run_id=run_id,
                created_at=now,
                updated_at=now,
                selected_models=request.models,
                dataset_fingerprint=dataset_hash,
                task_set_fingerprint=task_hash,
                task_ids=[task.task_id for task in tasks],
                run_status="queued",
                progress=ProgressSummary(total_calls=total, pending_calls=total),
                spending=SpendSummary(estimated_usd=estimate_total, max_spend_usd=request.max_spend_usd),
                prompt_version=request.prompt_version,
            )
            return self.store.create_run(run)
        finally:
            self._close(adapters)

    def estimate(self, request: ExperimentRequest) -> dict[str, Any]:
        """Estimate a validated request without keys, provider calls, or cache writes."""
        tasks, _, _ = self._resolve(request)
        for selection in request.models:
            try:
                validate_provider_model(selection.provider, selection.model)
            except ValueError as exc:
                raise ExperimentError(_redact(str(exc))) from None
        estimates, total = self._estimate_resolved(tasks, request.models)
        return {
            "selected_task_count": len(tasks),
            "per_model": [
                {
                    "provider": model.provider,
                    "model": model.model,
                    "task_count": estimate.total_tasks,
                    "cached_hits": estimate.cached_hits,
                    "uncached_calls": estimate.uncached_calls,
                    "estimated_usd": estimate.estimated_usd,
                }
                for model, estimate in zip(request.models, estimates, strict=True)
            ],
            "total_estimated_usd": total,
            "requested_budget_usd": request.max_spend_usd,
            "within_budget": total <= request.max_spend_usd + 1e-12,
            "estimate_is_guaranteed": False,
            "cost_assumptions": {
                "groq": {
                    "basis": "conservative token estimate",
                    "input_usd_per_million_tokens": GROQ_INPUT_USD_PER_MILLION_TOKENS,
                    "output_usd_per_million_tokens": GROQ_OUTPUT_USD_PER_MILLION_TOKENS,
                    "text_token_upper_bound": "UTF-8 bytes in the submitted prompt",
                    "image_input_tokens_per_task": 2048,
                    "images_per_task": 1,
                    "max_completion_tokens": 256,
                    "actual_cost_requires_usage": True,
                } if any(model.provider == "groq" for model in request.models) else None,
            },
        }

    def _estimate_resolved(
        self,
        tasks: list[Task],
        models: list[ModelSelection],
        *,
        run_id: str | None = None,
        cost_per_model: dict[str, float] | None = None,
    ) -> tuple[list[Any], float]:
        """Single shared estimate formula for preflight and persisted runs."""
        named_costs = []
        task_estimators: dict[str, Callable[[Task], float]] = {}
        for model in models:
            name = f"{model.provider}:{model.model}"
            if model.provider == "groq":
                named_costs.append((name, 0.0))
                task_estimators[name] = lambda task: estimate_groq_call_cost_usd(format_prompt(task.question))
            else:
                named_costs.append((name, (cost_per_model or {}).get(name, DEFAULT_COST_PER_CALL_USD[model.provider])))
        if run_id is not None:
            estimate_cache = DiskCache(self.store.root / "run-cache" / run_id)
            estimates = estimate_run_cost(tasks, named_costs, estimate_cache, task_cost_estimators=task_estimators)
        else:
            # This empty temporary cache cannot contain prior results and is
            # deleted after estimation; estimate_run_cost only reads it.
            with tempfile.TemporaryDirectory(prefix="vtf-estimate-") as temporary:
                estimate_cache = DiskCache(Path(temporary))
                estimates = estimate_run_cost(tasks, named_costs, estimate_cache, task_cost_estimators=task_estimators)
        return estimates, sum(item.estimated_usd for item in estimates)

    async def execute(self, run_id: str, request: ExperimentRequest) -> ExperimentRun:
        """Execute or recover all pending model/task calls for a stored run."""
        run = self.store.get_run(run_id)
        if run.run_status not in {"queued", "running"}:
            raise ExperimentError("only queued or interrupted runs can be executed")
        if [(x.provider, x.model) for x in request.models] != [(x.provider, x.model) for x in run.selected_models]:
            raise ExperimentError("request models do not match the stored run")
        tasks, dataset_hash, task_hash = self._resolve(request)
        if dataset_hash != run.dataset_fingerprint or task_hash != run.task_set_fingerprint or [x.task_id for x in tasks] != run.task_ids:
            raise ExperimentError("dataset or task selection no longer matches the stored run")
        adapters = self._adapters(request.models, request.timeout_seconds)
        lock = asyncio.Lock()
        try:
            existing = self.store.list_outcomes(run_id)
            done = {(x.provider, x.model, x.task_id) for x in existing}
            model_tasks: dict[str, list[Task]] = {}
            adapter_by_name: dict[str, tuple[ModelSelection, ModelAdapter, float]] = {}
            for selected, adapter, cost in adapters:
                name = f"{selected.provider}:{selected.model}"
                adapter_by_name[name] = (selected, adapter, cost)
                model_tasks[name] = [task for task in tasks if (selected.provider, selected.model, task.task_id) not in done]
            existing_estimate = sum(x.estimated_cost_usd or 0.0 for x in existing)
            remaining_budget = max(0.0, request.max_spend_usd - existing_estimate)
            uncached = 0
            run_cache = _RunCache(self.store.root / "run-cache" / run_id)
            for name, pending in model_tasks.items():
                item = adapter_by_name[name][0]
                cost = adapter_by_name[name][2]
                uncached += sum(
                    0.0 if run_cache.get(name, format_prompt(task.question), task.image_path) is not None else
                    estimate_groq_call_cost_usd(format_prompt(task.question)) if item.provider == "groq" else cost
                    for task in pending
                )
            if uncached > remaining_budget + 1e-12:
                raise BudgetRejected("estimated remaining spend exceeds the run's remaining budget")
            budget = Budget(max_calls=sum(len(values) for values in model_tasks.values()) * (request.max_retries + 1), max_spend_usd=remaining_budget)
            running = run.model_copy(update={"run_status": "running", "updated_at": _now()})
            self.store.update_run(running)

            async def persist(outcome: EvaluationOutcome) -> None:
                selected = adapter_by_name[outcome.model][0]
                score = outcome.score
                response = outcome.response
                task_prompt = format_prompt(next(task.question for task in tasks if task.task_id == outcome.task_id))
                actual_cost = None
                if selected.provider == "groq" and response is not None and not response.cached and response.input_tokens is not None and response.output_tokens is not None:
                    actual_cost = (response.input_tokens * GROQ_INPUT_USD_PER_MILLION_TOKENS + response.output_tokens * GROQ_OUTPUT_USD_PER_MILLION_TOKENS) / 1_000_000
                estimated = 0.0 if response is not None and response.cached else (
                    estimate_groq_call_cost_usd(task_prompt) * outcome.attempts if selected.provider == "groq"
                    else adapter_by_name[outcome.model][2] * outcome.attempts
                )
                task_result = TaskRunResult(
                    run_id=run_id,
                    task_id=outcome.task_id,
                    provider=selected.provider,
                    model=selected.model,
                    status="skipped_budget" if outcome.skipped_budget else "succeeded" if outcome.succeeded else "failed",
                    raw_response=_redact(response.raw_text) if response is not None else None,
                    normalized_answer=(sorted(score.parsed) if score is not None and isinstance(score.parsed, set) else score.parsed if score is not None and isinstance(score.parsed, (str, float, bool)) else None),
                    correct=score.correct if score is not None else None,
                    format_failure=score.format_failure if score is not None else False,
                    latency_ms=outcome.latency_ms,
                    input_tokens=response.input_tokens if response is not None else None,
                    output_tokens=response.output_tokens if response is not None else None,
                    estimated_cost_usd=estimated,
                    actual_cost_usd=actual_cost,
                    error_type=outcome.error_type,
                    error_message=_redact(outcome.error_message or "") if outcome.error_message else None,
                    retry=RetryInfo(attempts=outcome.attempts, retries=min(len(outcome.retryable_errors), max(0, outcome.attempts - 1)), retryable_errors=list(outcome.retryable_errors)),
                    cached=response.cached if response is not None else False,
                )
                async with lock:
                    self.store.put_outcome(task_result)
                    outcomes = self.store.list_outcomes(run_id)
                    updated = self._refresh(run, outcomes, {task.task_id: task.skill for task in tasks})
                    self.store.update_run(updated)

            runners: dict[str, EvaluationRunner] = {}
            for name, pending in model_tasks.items():
                _, adapter, cost = adapter_by_name[name]
                runners[name] = EvaluationRunner(
                    adapter=adapter,
                    model_name=name,
                    cache=run_cache,
                    budget=budget,
                    retries=request.max_retries,
                    cost_per_call_usd=cost,
                    cost_estimator=(lambda _image, prompt: estimate_groq_call_cost_usd(prompt)) if adapter_by_name[name][0].provider == "groq" else None,
                    max_concurrency=request.max_concurrency,
                    outcome_callback=persist,
                )
            # Each runner receives only its own unfinished task subset. A shared
            # semaphore enforces the configured cap across all selected models.
            shared_semaphore = asyncio.Semaphore(request.max_concurrency)
            for runner in runners.values():
                runner.semaphore = shared_semaphore
            await asyncio.gather(*(runners[name].evaluate(pending) for name, pending in model_tasks.items()))
            outcomes = self.store.list_outcomes(run_id)
            final = self._refresh(run, outcomes, {task.task_id: task.skill for task in tasks})
            counts = final.progress
            if counts.pending_calls:
                status = "running"
            elif counts.successful_calls == counts.total_calls:
                status = "completed"
            elif counts.successful_calls > 0:
                status = "completed_with_errors"
            elif counts.skipped_calls > 0 and counts.failed_calls == 0:
                status = "budget_exhausted"
            else:
                status = "failed"
            final = final.model_copy(update={"run_status": status, "updated_at": _now()})
            self.store.update_run(final)
            return final
        finally:
            self._close(adapters)

    async def run_experiment(self, request: ExperimentRequest) -> ExperimentRun:
        """Create then execute a run; the queued record exists before calls begin."""
        run = self.create_run(request)
        return await self.execute(run.run_id, request)

    @staticmethod
    def _refresh(run: ExperimentRun, outcomes: list[TaskRunResult], skill_by_task: dict[str, str]) -> ExperimentRun:
        total = run.progress.total_calls
        succeeded = sum(item.status == "succeeded" for item in outcomes)
        failed = sum(item.status == "failed" for item in outcomes)
        skipped = sum(item.status == "skipped_budget" for item in outcomes)
        completed = succeeded + failed + skipped
        correct = sum(item.correct is True for item in outcomes if item.status == "succeeded")
        accuracy = correct / succeeded if succeeded else None
        skill_values: dict[str, list[TaskRunResult]] = {}
        for outcome in outcomes:
            skill_values.setdefault(skill_by_task.get(outcome.task_id, "unknown"), []).append(outcome)
        by_model: dict[str, dict[str, Any]] = {}
        for model in run.selected_models:
            model_rows = [x for x in outcomes if x.provider == model.provider and x.model == model.model]
            model_success = [x for x in model_rows if x.status == "succeeded"]
            model_correct = sum(x.correct is True for x in model_success)
            by_model[f"{model.provider}:{model.model}"] = {
                "total": len(model_rows), "succeeded": len(model_success),
                "failed": sum(x.status == "failed" for x in model_rows),
                "skipped": sum(x.status == "skipped_budget" for x in model_rows),
                "correct": model_correct,
                "accuracy": model_correct / len(model_success) if model_success else None,
            }
        by_skill: dict[str, dict[str, Any]] = {}
        for skill, skill_rows in skill_values.items():
            successful = [item for item in skill_rows if item.status == "succeeded"]
            skill_correct = sum(item.correct is True for item in successful)
            by_skill[skill] = {
                "total": len(skill_rows), "succeeded": len(successful),
                "failed": sum(item.status == "failed" for item in skill_rows),
                "skipped": sum(item.status == "skipped_budget" for item in skill_rows),
                "correct": skill_correct,
                "accuracy": skill_correct / len(successful) if successful else None,
            }
        latencies = [item.latency_ms for item in outcomes if item.latency_ms is not None]
        input_tokens = [x.input_tokens for x in outcomes if x.input_tokens is not None]
        output_tokens = [x.output_tokens for x in outcomes if x.output_tokens is not None]
        actual = sum(x.actual_cost_usd or 0.0 for x in outcomes)
        metrics = AggregateMetrics(
            total=completed, succeeded=succeeded, failed=failed, skipped=skipped,
            correct=correct, accuracy=accuracy,
            format_failures=sum(x.format_failure for x in outcomes if x.status == "succeeded"),
            latency_ms_mean=sum(latencies) / len(latencies) if latencies else None,
            input_tokens=sum(input_tokens) if input_tokens else None,
            output_tokens=sum(output_tokens) if output_tokens else None,
            by_skill=by_skill, by_model=by_model,
        )
        progress = ProgressSummary(
            total_calls=total, completed_calls=completed, successful_calls=succeeded,
            failed_calls=failed, skipped_calls=skipped, pending_calls=total - completed,
            percent=100.0 if total == 0 else 100.0 * completed / total,
        )
        return run.model_copy(update={
            "updated_at": _now(), "progress": progress,
            "spending": run.spending.model_copy(update={"actual_known_usd": actual}),
            "aggregate_metrics": metrics,
            "error_summary": [{"type": item.error_type or "Error", "message": item.error_message or ""} for item in outcomes if item.status != "succeeded"][:50],
        })
