import asyncio
import json

import pytest

from vtf.eval.adapters import ProviderResponse, estimate_groq_call_cost_usd, format_prompt
from vtf.eval.experiments import BudgetRejected, ExperimentError, ExperimentService
from vtf.eval.schemas import ExperimentRequest
from vtf.eval.storage import ExperimentStore


class FakeAdapter:
    def __init__(self, provider: str, model: str, *, fail: bool = False, calls: list | None = None):
        self.provider, self.model, self.fail, self.calls = provider, model, fail, calls if calls is not None else []

    def ask_structured(self, image_path, prompt):
        self.calls.append((self.provider, self.model, image_path, prompt))
        if self.fail:
            raise RuntimeError("mock task failure")
        return ProviderResponse("Answer: 42", self.provider, self.model, 5, 2, 3)

    def ask(self, image_path, prompt):
        return self.ask_structured(image_path, prompt).text


def _dataset(tmp_path, count: int = 2):
    images = tmp_path / "images"
    images.mkdir(parents=True)
    rows = []
    for idx in range(count):
        name = f"t{idx}.png"
        (images / name).write_bytes(f"image-{idx}".encode())
        rows.append({
            "task_id": f"t{idx}", "image_path": f"images/{name}", "scene_id": f"s{idx}",
            "skill": "reading" if idx == 0 else "comparison", "subskill": "value",
            "question": f"What is value {idx}?", "answer_type": "numeric",
            "reference_answer": 42, "tolerance": 0,
            "difficulty": {"level": "easy", "chart_type": "bar"},
        })
    (tmp_path / "dataset.jsonl").write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")


def _request(models=None, **kw):
    value = {"models": models or [{"provider": "openai", "model": "gpt-4o-mini"}], "max_spend_usd": 1.0}
    value.update(kw)
    return ExperimentRequest.model_validate(value)


def _factory(*, calls=None, failing=(), cost=0.01):
    def build(spec):
        provider, model = spec.split(":", 1)
        return FakeAdapter(provider, model, fail=spec in failing, calls=calls), model, cost
    return build


def test_create_and_execute_two_models_on_identical_tasks(tmp_path):
    _dataset(tmp_path)
    calls = []
    service = ExperimentService(data_dir=tmp_path, store=ExperimentStore(tmp_path / "runs"), adapter_factory=_factory(calls=calls))
    request = _request(models=[{"provider": "openai", "model": "gpt-4o-mini"}, {"provider": "google", "model": "gemini-2.0-flash"}])
    run = service.create_run(request)
    assert service.store.get_run(run.run_id).run_status == "queued"
    completed = asyncio.run(service.execute(run.run_id, request))
    assert completed.run_status == "completed"
    assert completed.progress.successful_calls == 4
    assert {(call[2].name, call[3]) for call in calls} == {
        ("t0.png", "Answer: <value>\nQuestion: What is value 0?"),
        ("t1.png", "Answer: <value>\nQuestion: What is value 1?"),
    }
    assert len(calls) == 4
    assert len(service.store.list_outcomes(run.run_id)) == 4
    assert completed.aggregate_metrics.by_model["google:gemini-2.0-flash"]["succeeded"] == 2


def test_partial_failure_keeps_successful_outcomes(tmp_path):
    _dataset(tmp_path, count=1)
    service = ExperimentService(
        data_dir=tmp_path, store=ExperimentStore(tmp_path / "runs"),
        adapter_factory=_factory(failing={"google:gemini-2.0-flash"}),
    )
    request = _request(models=[{"provider": "openai", "model": "gpt-4o-mini"}, {"provider": "google", "model": "gemini-2.0-flash"}])
    run = asyncio.run(service.run_experiment(request))
    outcomes = service.store.list_outcomes(run.run_id)
    assert run.run_status == "completed_with_errors"
    assert sum(item.status == "succeeded" for item in outcomes) == 1
    assert sum(item.status == "failed" for item in outcomes) == 1


def test_invalid_task_ids_missing_key_and_unsupported_model(tmp_path, monkeypatch):
    _dataset(tmp_path, count=1)
    store = ExperimentStore(tmp_path / "runs")
    service = ExperimentService(data_dir=tmp_path, store=store, adapter_factory=_factory())
    with pytest.raises(ExperimentError, match="unknown task IDs"):
        service.create_run(_request(task_selection={"mode": "ids", "task_ids": ["missing"]}))
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    real = ExperimentService(data_dir=tmp_path, store=store)
    with pytest.raises(ExperimentError, match="API key is not configured"):
        real.create_run(_request())
    with pytest.raises(ExperimentError, match="unsupported openai image-capable model"):
        service.create_run(_request(models=[{"provider": "openai", "model": "gpt-future"}]))
    assert store.list_runs() == []


def test_budget_rejected_before_provider_call_or_run_creation(tmp_path):
    _dataset(tmp_path, count=1)
    calls = []
    service = ExperimentService(data_dir=tmp_path, store=ExperimentStore(tmp_path / "runs"), adapter_factory=_factory(calls=calls, cost=2.0))
    with pytest.raises(BudgetRejected):
        service.create_run(_request(max_spend_usd=1.0))
    assert calls == []
    assert service.store.list_runs() == []


def test_recovery_skips_existing_task_model_results(tmp_path):
    _dataset(tmp_path, count=2)
    calls = []
    service = ExperimentService(data_dir=tmp_path, store=ExperimentStore(tmp_path / "runs"), adapter_factory=_factory(calls=calls))
    request = _request()
    run = service.create_run(request)
    tasks, _, _ = service._resolve(request)
    from vtf.eval.runner import EvaluationOutcome
    from vtf.eval.scorer import score_task
    from vtf.eval.adapters import ProviderResponse
    from vtf.eval.schemas import RetryInfo, TaskRunResult
    score = score_task(tasks[0], "Answer: 42")
    service.store.put_outcome(TaskRunResult(
        run_id=run.run_id, task_id="t0", provider="openai", model="gpt-4o-mini",
        status="succeeded", raw_response="Answer: 42", normalized_answer=42.0,
        correct=score.correct, retry=RetryInfo(attempts=1, retries=0), estimated_cost_usd=0.01,
    ))
    completed = asyncio.run(service.execute(run.run_id, request))
    assert completed.run_status == "completed"
    assert len(calls) == 1
    assert calls[0][2].name == "t1.png"


def test_groq_run_uses_task_estimate_and_records_actual_token_cost(tmp_path):
    _dataset(tmp_path, count=1)
    calls = []
    service = ExperimentService(
        data_dir=tmp_path,
        store=ExperimentStore(tmp_path / "groq-runs"),
        adapter_factory=lambda _spec: (FakeAdapter("groq", "qwen/qwen3.8-27b", calls=calls), "qwen/qwen3.8-27b", 0.0),
    )
    request = _request(models=[{"provider": "groq", "model": "qwen/qwen3.8-27b"}])
    estimate = service.estimate(request)
    run = service.create_run(request)
    expected_estimate = estimate_groq_call_cost_usd(format_prompt("What is value 0?"))
    assert estimate["total_estimated_usd"] == run.spending.estimated_usd
    assert estimate["cost_assumptions"]["groq"]["image_input_tokens_per_task"] == 2048
    assert run.spending.estimated_usd >= expected_estimate
    completed = asyncio.run(service.execute(run.run_id, request))
    outcome = service.store.list_outcomes(run.run_id)[0]
    expected_actual = (5 * 0.80 + 2 * 4.00) / 1_000_000
    assert completed.spending.actual_known_usd == expected_actual
    assert outcome.estimated_cost_usd == expected_estimate
    assert len(calls) == 1
