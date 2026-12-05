import asyncio
import json
import time
from pathlib import Path

from fastapi.testclient import TestClient
import httpx

from vtf.eval.adapters import DEFAULT_COST_PER_CALL_USD, MODEL_CAPABILITIES
from vtf.eval.adapters import GoogleAdapter, ProviderResponse
from vtf.eval.experiments import ExperimentError, ExperimentService
from vtf.eval.schemas import ExperimentRequest
from vtf.eval.storage import ExperimentStore
from vtf.api import create_app


class ApiAdapter:
    provider = "openai"
    model = "gpt-4o-mini"

    def __init__(self, *, fail: bool = False, response: str = "Answer: 42"):
        self.fail = fail
        self.response = response

    def ask_structured(self, image_path: Path, prompt: str) -> ProviderResponse:
        if self.fail:
            raise RuntimeError("simulated provider problem")
        return ProviderResponse(self.response, self.provider, self.model, 4, 2, 5)

    def ask(self, image_path: Path, prompt: str) -> str:
        return self.ask_structured(image_path, prompt).text


def _dataset(root: Path) -> None:
    (root / "images").mkdir(parents=True)
    (root / "images" / "task.png").write_bytes(b"test image")
    task = {
        "task_id": "task-1", "image_path": "images/task.png", "scene_id": "scene-1",
        "skill": "reading", "subskill": "exact_value", "question": "What is shown?",
        "answer_type": "numeric", "reference_answer": 42, "tolerance": 0,
        "difficulty": {"level": "easy"},
    }
    (root / "dataset.jsonl").write_text(json.dumps(task) + "\n", encoding="utf-8")


def _service(root: Path, *, factory=None) -> ExperimentService:
    return ExperimentService(
        data_dir=root,
        store=ExperimentStore(root / "experiment-runs"),
        adapter_factory=factory or (lambda _spec: (ApiAdapter(), "gpt-4o-mini", 0.01)),
    )


def _body(**extra):
    body = {"models": [{"provider": "openai", "model": "gpt-4o-mini"}], "max_spend_usd": 1.0}
    body.update(extra)
    return body


def test_create_returns_202_and_record_precedes_execution(tmp_path):
    _dataset(tmp_path)
    service = _service(tmp_path)
    original_execute = service.execute
    observed = []

    async def checked_execute(run_id, request):
        observed.append((service.store.get_run(run_id).run_status, service.store.get_request(run_id) is not None))
        return await original_execute(run_id, request)

    service.execute = checked_execute
    with TestClient(create_app(data_dir=tmp_path, experiment_service=service)) as client:
        response = client.post("/api/experiments", json=_body())
        assert response.status_code == 202
        run_id = response.json()["run"]["run_id"]
        assert response.json()["run"]["run_status"] == "queued"
        for _ in range(100):
            detail = client.get(f"/api/experiments/{run_id}")
            if detail.json()["run"]["run_status"] == "completed":
                break
            time.sleep(0.01)
        assert detail.json()["run"]["run_status"] == "completed"
        assert len(detail.json()["outcomes"]) == 1
    assert observed == [("queued", True)]


def test_list_ordering_detail_and_unknown_run(tmp_path):
    _dataset(tmp_path)
    service = _service(tmp_path)
    request = ExperimentRequest.model_validate(_body())
    first = service.create_run(request)
    time.sleep(0.002)
    second = service.create_run(request)
    with TestClient(create_app(data_dir=tmp_path, experiment_service=service)) as client:
        listing = client.get("/api/experiments?limit=1&offset=0")
        assert listing.status_code == 200
        assert listing.json()["total"] == 2
        assert listing.json()["items"][0]["run_id"] == second.run_id
        assert client.get(f"/api/experiments/{first.run_id}").json()["run"]["run_id"] == first.run_id
        assert client.get("/api/experiments/not-a-run").status_code == 404


def test_invalid_request_does_not_echo_api_key(tmp_path):
    _dataset(tmp_path)
    service = _service(tmp_path)
    secret = "sk-test-secret-that-must-not-echo"
    with TestClient(create_app(data_dir=tmp_path, experiment_service=service)) as client:
        response = client.post("/api/experiments", json={**_body(), "api_key": secret})
    assert response.status_code == 422
    assert secret not in response.text


def test_provider_configuration_and_budget_http_errors(tmp_path):
    _dataset(tmp_path)
    missing = _service(tmp_path, factory=lambda _spec: None)
    expensive = _service(tmp_path, factory=lambda _spec: (ApiAdapter(), "gpt-4o-mini", 2.0))
    with TestClient(create_app(data_dir=tmp_path, experiment_service=missing)) as client:
        no_key = client.post("/api/experiments", json=_body())
    with TestClient(create_app(data_dir=tmp_path, experiment_service=expensive)) as client:
        over_budget = client.post("/api/experiments", json=_body(max_spend_usd=1.0))
    assert no_key.status_code == 503
    assert no_key.json()["detail"]["code"] == "provider_configuration_unavailable"
    assert over_budget.status_code == 409
    assert over_budget.json()["detail"]["code"] == "budget_rejected"


def test_background_exception_is_persisted_as_failed(tmp_path):
    _dataset(tmp_path)
    service = _service(tmp_path)

    async def fail_execution(run_id, request):
        raise ExperimentError("safe execution error")

    service.execute = fail_execution
    with TestClient(create_app(data_dir=tmp_path, experiment_service=service)) as client:
        created = client.post("/api/experiments", json=_body())
        run_id = created.json()["run"]["run_id"]
        for _ in range(100):
            detail = client.get(f"/api/experiments/{run_id}")
            if detail.json()["run"]["run_status"] == "failed":
                break
            time.sleep(0.01)
        assert detail.json()["run"]["run_status"] == "failed"
        assert detail.json()["run"]["error_summary"][-1]["type"] == "ExperimentError"


def test_duplicate_schedule_is_ignored(tmp_path):
    _dataset(tmp_path)
    service = _service(tmp_path)
    request = ExperimentRequest.model_validate(_body())
    run = service.create_run(request)
    app = create_app(data_dir=tmp_path, experiment_service=service)
    calls = []
    original_execute = service.execute
    gate = asyncio.Event()

    async def delayed_execute(run_id, request):
        calls.append(run_id)
        await gate.wait()
        return await original_execute(run_id, request)

    service.execute = delayed_execute

    async def schedule_twice():
        first = await app.state.schedule_experiment(run.run_id, request)
        second = await app.state.schedule_experiment(run.run_id, request)
        gate.set()
        await app.state._experiment_tasks[run.run_id]
        return first, second

    assert asyncio.run(schedule_twice()) == (True, False)
    assert calls == [run.run_id]


def test_startup_recovers_interrupted_run_from_saved_request(tmp_path):
    _dataset(tmp_path)
    service = _service(tmp_path)
    request = ExperimentRequest.model_validate(_body())
    run = service.create_run(request)
    service.store.save_request(run.run_id, request)
    with TestClient(create_app(data_dir=tmp_path, experiment_service=service)) as client:
        for _ in range(100):
            detail = client.get(f"/api/experiments/{run.run_id}")
            if detail.json()["run"]["run_status"] == "completed":
                break
            time.sleep(0.01)
        assert detail.json()["run"]["run_status"] == "completed"


def test_secret_in_task_response_is_redacted_from_experiment_api(tmp_path, monkeypatch):
    _dataset(tmp_path)
    secret = "opaque-provider-secret-value"
    monkeypatch.setenv("OPENAI_API_KEY", secret)
    service = _service(tmp_path, factory=lambda _spec: (ApiAdapter(response=f"Answer: 42 {secret}"), "gpt-4o-mini", 0.01))
    with TestClient(create_app(data_dir=tmp_path, experiment_service=service)) as client:
        created = client.post("/api/experiments", json=_body())
        run_id = created.json()["run"]["run_id"]
        for _ in range(100):
            detail = client.get(f"/api/experiments/{run_id}")
            if detail.json()["run"]["run_status"] == "completed":
                break
            time.sleep(0.01)
        assert secret not in detail.text
        assert "[REDACTED]" in detail.text


def test_gemini_provider_diagnostic_persists_and_is_returned_by_detail_api(tmp_path):
    _dataset(tmp_path)
    message = "Request rejected for invalid argument"
    body = {"error": {"code": 400, "message": message, "status": "INVALID_ARGUMENT"}}
    transport = httpx.MockTransport(lambda _request: httpx.Response(400, json=body))
    service = _service(tmp_path, factory=lambda _spec: (GoogleAdapter(model="gemini-2.5-flash", api_key="test-key", transport=transport), "gemini-2.5-flash", 0.01))
    with TestClient(create_app(data_dir=tmp_path, experiment_service=service)) as client:
        created = client.post("/api/experiments", json=_body(models=[{"provider": "google", "model": "gemini-2.5-flash"}]))
        run_id = created.json()["run"]["run_id"]
        for _ in range(100):
            detail = client.get(f"/api/experiments/{run_id}")
            if detail.json()["run"]["run_status"] == "failed":
                break
            time.sleep(0.01)
        assert detail.status_code == 200
        outcome = detail.json()["outcomes"][0]
        assert outcome["error_type"] == "InvalidRequestError"
        assert "HTTP 400" in outcome["error_message"]
        assert "INVALID_ARGUMENT" in outcome["error_message"]
        assert message in outcome["error_message"]
        assert "Content-Type=application/json" in outcome["error_message"]
        assert "body_length=" in outcome["error_message"]
        assert "JSON parsed" in outcome["error_message"]
        persisted = service.store.list_outcomes(run_id)[0]
        assert persisted.error_message == outcome["error_message"]


def test_config_endpoint_returns_registry_and_no_private_values(tmp_path, monkeypatch):
    _dataset(tmp_path)
    secret = "do-not-return-this-provider-key"
    monkeypatch.setenv("OPENAI_API_KEY", secret)
    service = _service(tmp_path)
    with TestClient(create_app(data_dir=tmp_path, experiment_service=service)) as client:
        response = client.get("/api/experiments/config")
    assert response.status_code == 200
    config = response.json()
    assert {item["provider"]: set(item["models"]) for item in config["providers"]} == {
        provider: set(models) for provider, models in MODEL_CAPABILITIES.items()
    }
    assert secret not in response.text
    assert str(tmp_path) not in response.text
    assert config["request_defaults"]["max_concurrency"] == ExperimentRequest.model_fields["max_concurrency"].default


def test_estimate_endpoint_all_selection_modes_and_multiple_models(tmp_path, monkeypatch):
    _dataset(tmp_path)
    (tmp_path / "images" / "task-2.png").write_bytes(b"second image")
    second = {
        "task_id": "task-2", "image_path": "images/task-2.png", "scene_id": "scene-2",
        "skill": "comparison", "subskill": "highest", "question": "Which is larger?",
        "answer_type": "numeric", "reference_answer": 8, "tolerance": 0,
        "difficulty": {"level": "hard", "chart_type": "line", "axis_type": "log"},
    }
    with (tmp_path / "dataset.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(second) + "\n")
    # The estimator must not need credentials or invoke the injected adapter factory.
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    builds = []
    service = _service(tmp_path, factory=lambda spec: builds.append(spec))
    body = _body(models=[
        {"provider": "openai", "model": "gpt-4o-mini"},
        {"provider": "google", "model": "gemini-2.0-flash"},
    ])
    with TestClient(create_app(data_dir=tmp_path, experiment_service=service)) as client:
        all_tasks = client.post("/api/experiments/estimate", json=body)
        by_ids = client.post("/api/experiments/estimate", json={**body, "task_selection": {"mode": "ids", "task_ids": ["task-2"]}})
        filtered = client.post("/api/experiments/estimate", json={**body, "task_selection": {"mode": "filter", "filters": {"skill": "reading"}}})
    assert all_tasks.status_code == by_ids.status_code == filtered.status_code == 200
    result = all_tasks.json()
    assert result["selected_task_count"] == 2
    assert result["total_estimated_usd"] == sum(DEFAULT_COST_PER_CALL_USD[p] * 2 for p in ("openai", "google"))
    assert [row["provider"] for row in result["per_model"]] == ["openai", "google"]
    assert all_tasks.json()["estimate_is_guaranteed"] is False
    assert by_ids.json()["selected_task_count"] == 1
    assert filtered.json()["selected_task_count"] == 1
    assert builds == []
    assert service.store.list_runs() == []
    assert not list((service.store.root / "run-cache").glob("**/*.json"))


def test_groq_estimate_is_available_without_credentials_or_adapter_calls(tmp_path, monkeypatch):
    _dataset(tmp_path)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    builds = []
    service = _service(tmp_path, factory=lambda spec: builds.append(spec))
    body = _body(models=[{"provider": "groq", "model": "qwen/qwen3.8-27b"}])
    with TestClient(create_app(data_dir=tmp_path, experiment_service=service)) as client:
        response = client.post("/api/experiments/estimate", json=body)
    assert response.status_code == 200
    data = response.json()
    assert data["selected_task_count"] == 1
    assert data["per_model"][0]["provider"] == "groq"
    assert data["cost_assumptions"]["groq"]["image_input_tokens_per_task"] == 2048
    assert data["estimate_is_guaranteed"] is False
    assert builds == []


def test_estimate_matches_run_creation_calculation_and_budget_comparison(tmp_path):
    _dataset(tmp_path)
    service = _service(tmp_path, factory=lambda _spec: (ApiAdapter(), "gpt-4o-mini", DEFAULT_COST_PER_CALL_USD["openai"]))
    request = ExperimentRequest.model_validate(_body(max_spend_usd=0.001))
    estimate = service.estimate(request)
    assert estimate["within_budget"] is False
    assert estimate["total_estimated_usd"] == DEFAULT_COST_PER_CALL_USD["openai"]
    # Run creation and preflight share the same estimator; this cap is sufficient
    # to reach run persistence and the estimate carried by that run must match.
    run_request = ExperimentRequest.model_validate(_body(max_spend_usd=1.0))
    run_estimate = service.estimate(run_request)
    run = service.create_run(run_request)
    assert run.spending.estimated_usd == run_estimate["total_estimated_usd"]
    assert run_estimate["within_budget"] is True
    assert service.store.list_outcomes(run.run_id) == []


def test_estimate_invalid_model_task_and_missing_data_are_safe(tmp_path):
    _dataset(tmp_path)
    service = _service(tmp_path)
    with TestClient(create_app(data_dir=tmp_path, experiment_service=service)) as client:
        invalid_model = client.post("/api/experiments/estimate", json=_body(models=[{"provider": "openai", "model": "not-allowlisted"}]))
        invalid_task = client.post("/api/experiments/estimate", json={**_body(), "task_selection": {"mode": "ids", "task_ids": ["missing"]}})
        malformed = client.post("/api/experiments/estimate", json={"api_key": "sensitive-value"})
    assert invalid_model.status_code == 422
    assert invalid_task.status_code == 422
    assert malformed.status_code == 422
    assert "sensitive-value" not in malformed.text
    (tmp_path / "dataset.jsonl").unlink()
    with TestClient(create_app(data_dir=tmp_path, experiment_service=service)) as client:
        missing = client.post("/api/experiments/estimate", json=_body())
    assert missing.status_code == 503
    assert str(tmp_path) not in missing.text
