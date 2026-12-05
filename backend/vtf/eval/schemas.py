"""Pydantic contracts for durable multimodal evaluation runs."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Provider = Literal["openai", "anthropic", "google", "groq"]
RunStatus = Literal[
    "queued",
    "running",
    "completed",
    "completed_with_errors",
    "failed",
    "cancelled",
    "budget_exhausted",
]
TaskRunStatus = Literal["succeeded", "failed", "skipped_budget"]


class StrictModel(BaseModel):
    """Common strict configuration for persisted API contracts."""

    model_config = ConfigDict(extra="forbid", strict=True)


class ModelSelection(StrictModel):
    """One allowlisted provider and its provider-specific model identifier."""

    provider: Provider
    model: str = Field(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")


class TaskSelection(StrictModel):
    """Task source selection, resolved once to ordered task IDs per run."""

    mode: Literal["all", "ids", "filter"] = "all"
    task_ids: list[str] | None = None
    filters: dict[str, str | list[str]] | None = None
    max_tasks: int | None = Field(default=None, ge=1, le=2000)

    _SUPPORTED_FILTERS = frozenset({"skill", "difficulty.level", "chart_type", "axis_type"})

    @model_validator(mode="after")
    def validate_selection(self) -> "TaskSelection":
        if self.mode == "all":
            if self.task_ids is not None or self.filters is not None:
                raise ValueError("mode 'all' does not accept task_ids or filters")
        elif self.mode == "ids":
            if self.filters is not None:
                raise ValueError("mode 'ids' does not accept filters")
            if not self.task_ids:
                raise ValueError("mode 'ids' requires a non-empty task_ids list")
            if any(not task_id.strip() for task_id in self.task_ids):
                raise ValueError("task_ids must not contain empty values")
            if len(set(self.task_ids)) != len(self.task_ids):
                raise ValueError("task_ids must be unique")
        else:
            if self.task_ids is not None:
                raise ValueError("mode 'filter' does not accept task_ids")
            if not self.filters:
                raise ValueError("mode 'filter' requires at least one filter")
            unsupported = set(self.filters) - self._SUPPORTED_FILTERS
            if unsupported:
                raise ValueError(f"unsupported task selection fields: {sorted(unsupported)}")
            if any(not key.strip() for key in self.filters):
                raise ValueError("filter field names must not be empty")
            if any(
                isinstance(value, str) and not value.strip()
                or isinstance(value, list) and (not value or any(not item.strip() for item in value))
                for value in self.filters.values()
            ):
                raise ValueError("filter values must not be empty")
        return self


class ExperimentRequest(StrictModel):
    """Validated request parameters for an evaluation experiment."""

    models: list[ModelSelection] = Field(min_length=1, max_length=8)
    task_selection: TaskSelection = Field(default_factory=TaskSelection)
    max_spend_usd: float = Field(gt=0, le=1000, allow_inf_nan=False)
    timeout_seconds: float = Field(default=30.0, gt=0, le=300, allow_inf_nan=False)
    max_retries: int = Field(default=2, ge=0, le=5)
    max_concurrency: int = Field(default=4, ge=1, le=16)
    prompt_version: str = Field(default="v1", min_length=1, max_length=40)

    @model_validator(mode="after")
    def validate_unique_models(self) -> "ExperimentRequest":
        identities = [(item.provider, item.model.casefold()) for item in self.models]
        if len(set(identities)) != len(identities):
            raise ValueError("model selections must be unique")
        return self


class ProgressSummary(StrictModel):
    """Recoverable counts for model-task calls in a run."""

    total_calls: int = Field(ge=0)
    completed_calls: int = Field(default=0, ge=0)
    successful_calls: int = Field(default=0, ge=0)
    failed_calls: int = Field(default=0, ge=0)
    skipped_calls: int = Field(default=0, ge=0)
    pending_calls: int = Field(ge=0)
    percent: float = Field(default=0.0, ge=0, le=100, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_counts(self) -> "ProgressSummary":
        if self.completed_calls != self.successful_calls + self.failed_calls + self.skipped_calls:
            raise ValueError("completed_calls must equal successful + failed + skipped calls")
        if self.completed_calls + self.pending_calls != self.total_calls:
            raise ValueError("completed_calls + pending_calls must equal total_calls")
        expected = 100.0 if self.total_calls == 0 else 100.0 * self.completed_calls / self.total_calls
        if abs(self.percent - expected) > 1e-6:
            raise ValueError("percent must match completed_calls / total_calls")
        return self


class SpendSummary(StrictModel):
    """Estimated and provider-reported spend, kept as distinct quantities."""

    estimated_usd: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    actual_known_usd: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    max_spend_usd: float = Field(gt=0, le=1000, allow_inf_nan=False)
    pricing_basis: Literal["fixed_estimate", "provider_usage", "mixed"] = "fixed_estimate"
    estimate_is_guaranteed: Literal[False] = False


class AggregateMetrics(StrictModel):
    """Aggregate scores across successful responses, with explicit failures."""

    total: int = Field(ge=0)
    succeeded: int = Field(ge=0)
    failed: int = Field(ge=0)
    skipped: int = Field(default=0, ge=0)
    correct: int = Field(ge=0)
    accuracy: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    format_failures: int = Field(default=0, ge=0)
    latency_ms_mean: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    by_skill: dict[str, dict[str, Any]] = Field(default_factory=dict)
    by_model: dict[str, dict[str, Any]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_metrics(self) -> "AggregateMetrics":
        if self.succeeded + self.failed + self.skipped != self.total:
            raise ValueError("succeeded + failed + skipped must equal total")
        if self.correct > self.succeeded:
            raise ValueError("correct cannot exceed succeeded")
        if self.accuracy is None:
            if self.succeeded:
                raise ValueError("accuracy is required when there are successful results")
        elif not self.succeeded or abs(self.accuracy - self.correct / self.succeeded) > 1e-6:
            raise ValueError("accuracy must equal correct / succeeded")
        return self


class ExperimentRun(StrictModel):
    """Run metadata persisted independently of legacy benchmark artifacts."""

    run_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    created_at: datetime
    updated_at: datetime
    selected_models: list[ModelSelection] = Field(min_length=1, max_length=8)
    dataset_fingerprint: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    task_set_fingerprint: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    task_ids: list[str] = Field(min_length=1)
    run_status: RunStatus
    progress: ProgressSummary
    spending: SpendSummary
    aggregate_metrics: AggregateMetrics | None = None
    prompt_version: str = Field(default="v1", min_length=1, max_length=40)
    error_summary: list[dict[str, str]] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_run_identity(self) -> "ExperimentRun":
        if self.updated_at < self.created_at:
            raise ValueError("updated_at must not precede created_at")
        if not self.task_ids or any(not item.strip() for item in self.task_ids):
            raise ValueError("task_ids must be non-empty")
        if len(set(self.task_ids)) != len(self.task_ids):
            raise ValueError("task_ids must be unique")
        if self.progress.total_calls != len(self.task_ids) * len(self.selected_models):
            raise ValueError("total_calls must match task_ids multiplied by selected_models")
        return self


class RetryInfo(StrictModel):
    """Attempt counts and retryable error categories for one call."""

    attempts: int = Field(ge=0)
    retries: int = Field(ge=0)
    retryable_errors: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_attempts(self) -> "RetryInfo":
        if self.retries > max(0, self.attempts - 1):
            raise ValueError("retries cannot exceed attempts minus one")
        return self


class TaskRunResult(StrictModel):
    """Durable outcome for one run, model, and task tuple."""

    run_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    task_id: str = Field(min_length=1)
    provider: Provider
    model: str = Field(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
    status: TaskRunStatus
    raw_response: str | None = Field(default=None, max_length=32_000)
    normalized_answer: str | float | bool | list[str] | None = None
    correct: bool | None = None
    format_failure: bool = False
    latency_ms: int | None = Field(default=None, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    estimated_cost_usd: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    actual_cost_usd: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    error_type: str | None = Field(default=None, max_length=120)
    error_message: str | None = Field(default=None, max_length=2000)
    retry: RetryInfo
    cached: bool = False

    @model_validator(mode="after")
    def validate_result_state(self) -> "TaskRunResult":
        if self.status == "succeeded":
            if self.raw_response is None or self.correct is None:
                raise ValueError("succeeded results require raw_response and correctness")
            if self.error_type is not None or self.error_message is not None:
                raise ValueError("succeeded results cannot contain an error")
        elif self.status == "failed":
            if not self.error_type:
                raise ValueError("failed results require error_type")
            if self.correct is not None:
                raise ValueError("failed results cannot have a correctness score")
        elif self.status == "skipped_budget":
            if self.correct is not None:
                raise ValueError("skipped results cannot have a correctness score")
        return self
