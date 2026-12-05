from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from vtf.eval.schemas import (
    AggregateMetrics,
    ExperimentRequest,
    ExperimentRun,
    ModelSelection,
    ProgressSummary,
    RetryInfo,
    SpendSummary,
    TaskRunResult,
    TaskSelection,
)


def _model(provider: str = "openai", model: str = "gpt-4o-mini") -> ModelSelection:
    return ModelSelection(provider=provider, model=model)  # type: ignore[arg-type]


def _request(**overrides: object) -> ExperimentRequest:
    values: dict[str, object] = {
        "models": [_model()],
        "max_spend_usd": 2.0,
    }
    values.update(overrides)
    return ExperimentRequest.model_validate(values)


def test_model_selection_and_request_reject_invalid_or_duplicate_models() -> None:
    with pytest.raises(ValidationError):
        ModelSelection(provider="unknown", model="x")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ModelSelection(provider="openai", model="bad model")
    with pytest.raises(ValidationError):
        _request(models=[_model(), _model(model="GPT-4O-MINI")])
    with pytest.raises(ValidationError):
        _request(models=[])
    with pytest.raises(ValidationError):
        _request(api_key="secret")
    assert ModelSelection(provider="groq", model="qwen/qwen3.8-27b").provider == "groq"


@pytest.mark.parametrize(
    "selection",
    [
        {"mode": "unknown"},
        {"mode": "ids"},
        {"mode": "ids", "task_ids": [""]},
        {"mode": "ids", "task_ids": ["t1", "t1"]},
        {"mode": "ids", "task_ids": ["t1"], "filters": {"skill": "reading"}},
        {"mode": "all", "task_ids": ["t1"]},
        {"mode": "filter", "filters": {"unknown_field": "x"}},
        {"mode": "filter", "filters": {}},
        {"mode": "filter", "filters": {"skill": "  "}},
    ],
)
def test_task_selection_rejects_invalid_modes_ids_and_fields(selection: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        TaskSelection.model_validate(selection)


def test_task_selection_accepts_each_supported_selection_mode() -> None:
    assert TaskSelection(mode="all").mode == "all"
    assert TaskSelection(mode="ids", task_ids=["t1", "t2"]).task_ids == ["t1", "t2"]
    filtered = TaskSelection(mode="filter", filters={"skill": ["reading"], "chart_type": "bar"})
    assert filtered.filters is not None


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_spend_usd": 0.0},
        {"max_spend_usd": -1.0},
        {"max_spend_usd": 1001.0},
        {"timeout_seconds": 0.0},
        {"timeout_seconds": 301.0},
        {"max_retries": -1},
        {"max_retries": 6},
        {"max_concurrency": 0},
        {"max_concurrency": 17},
    ],
)
def test_experiment_request_rejects_out_of_range_limits(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _request(**overrides)


def test_progress_spend_and_aggregate_metrics_validation() -> None:
    progress = ProgressSummary(
        total_calls=4,
        completed_calls=2,
        successful_calls=1,
        failed_calls=1,
        pending_calls=2,
        percent=50.0,
    )
    assert progress.pending_calls == 2
    with pytest.raises(ValidationError):
        ProgressSummary(total_calls=3, completed_calls=1, successful_calls=1, failed_calls=0, pending_calls=1)

    spend = SpendSummary(estimated_usd=0.5, actual_known_usd=0.2, max_spend_usd=1.0)
    assert spend.estimated_usd != spend.actual_known_usd
    assert spend.estimate_is_guaranteed is False

    metrics = AggregateMetrics(total=3, succeeded=2, failed=1, correct=1, accuracy=0.5)
    assert metrics.accuracy == 0.5
    with pytest.raises(ValidationError):
        AggregateMetrics(total=2, succeeded=2, failed=0, correct=1, accuracy=1.0)


def test_run_and_task_result_contracts_support_recovery_state() -> None:
    now = datetime.now(UTC)
    run = ExperimentRun(
        run_id="run_123",
        created_at=now,
        updated_at=now,
        selected_models=[_model()],
        dataset_fingerprint="a" * 64,
        task_set_fingerprint="b" * 64,
        task_ids=["t1", "t2"],
        run_status="running",
        progress=ProgressSummary(total_calls=2, completed_calls=1, successful_calls=1, pending_calls=1, percent=50.0),
        spending=SpendSummary(estimated_usd=0.1, max_spend_usd=1.0),
    )
    assert run.run_status == "running"
    assert run.progress.pending_calls == 1
    with pytest.raises(ValidationError):
        ExperimentRun.model_validate({**run.model_dump(), "task_ids": ["t1", "t1"]})
    with pytest.raises(ValidationError):
        ExperimentRun.model_validate({**run.model_dump(), "api_key": "secret"})

    completed = TaskRunResult(
        run_id="run_123",
        task_id="t1",
        provider="openai",
        model="gpt-4o-mini",
        status="succeeded",
        raw_response="Answer: 42",
        normalized_answer=42.0,
        correct=True,
        retry=RetryInfo(attempts=1, retries=0),
    )
    assert completed.correct is True
    with pytest.raises(ValidationError):
        RetryInfo(attempts=1, retries=1)
    with pytest.raises(ValidationError):
        TaskRunResult(
            run_id="run_123", task_id="t2", provider="google", model="gemini-2.0-flash",
            status="failed", retry=RetryInfo(attempts=3, retries=2),
        )
