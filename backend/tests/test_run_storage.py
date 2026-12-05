from datetime import UTC, datetime
import json

import pytest

from vtf.eval.schemas import (
    ExperimentRun, ModelSelection, ProgressSummary, RetryInfo, SpendSummary,
    TaskRunResult,
)
from vtf.eval.storage import ExperimentStore, RunStorageError


def _run(run_id: str = "run_test") -> ExperimentRun:
    now = datetime.now(UTC)
    return ExperimentRun(
        run_id=run_id, created_at=now, updated_at=now,
        selected_models=[ModelSelection(provider="openai", model="gpt-4o-mini")],
        dataset_fingerprint="a" * 64, task_set_fingerprint="b" * 64,
        task_ids=["t1"], run_status="queued",
        progress=ProgressSummary(total_calls=1, pending_calls=1),
        spending=SpendSummary(max_spend_usd=1.0),
    )


def _result(**overrides: object) -> TaskRunResult:
    fields: dict[str, object] = dict(
        run_id="run_test", task_id="t1", provider="openai", model="gpt-4o-mini",
        status="succeeded", raw_response="Answer: 42", normalized_answer=42.0,
        correct=True, retry=RetryInfo(attempts=1, retries=0),
    )
    fields.update(overrides)
    return TaskRunResult.model_validate(fields)


def test_create_get_update_and_restart_reload(tmp_path) -> None:
    store = ExperimentStore(tmp_path / "runs")
    created = store.create_run(_run())
    store.put_outcome(_result())
    reloaded = ExperimentStore(tmp_path / "runs")
    assert reloaded.get_run(created.run_id).run_status == "queued"
    assert reloaded.list_outcomes(created.run_id)[0].correct is True
    updated = created.model_copy(update={"run_status": "running"})
    reloaded.update_run(updated)
    assert ExperimentStore(tmp_path / "runs").get_run(created.run_id).run_status == "running"


def test_malformed_metadata_and_incomplete_outcome_recovery(tmp_path) -> None:
    store = ExperimentStore(tmp_path / "runs")
    store.create_run(_run())
    path = tmp_path / "runs" / "run_test" / "outcomes" / "broken.json"
    path.write_text('{"unfinished":', encoding="utf-8")
    assert store.list_outcomes("run_test") == []
    (tmp_path / "runs" / "run_test" / "run.json").write_text("{}", encoding="utf-8")
    with pytest.raises(RunStorageError):
        store.get_run("run_test")
    assert store.list_runs() == []


def test_outcome_storage_redacts_credentials(tmp_path) -> None:
    store = ExperimentStore(tmp_path / "runs")
    store.create_run(_run())
    store.put_outcome(_result(raw_response="key sk-12345678901234567890 Answer: 42"))
    text = (tmp_path / "runs" / "run_test" / "outcomes" / f"{store.outcome_key(_result())}.json").read_text(encoding="utf-8")
    assert "sk-12345678901234567890" not in text
    assert "[REDACTED]" in text


def test_missing_run_and_duplicate_create(tmp_path) -> None:
    store = ExperimentStore(tmp_path / "runs")
    with pytest.raises(FileNotFoundError):
        store.get_run("missing")
    store.create_run(_run())
    with pytest.raises(FileExistsError):
        store.create_run(_run())
