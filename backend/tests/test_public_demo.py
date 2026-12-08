from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from vtf.api import REPO_ROOT, create_app
from vtf.eval.adapters import ProviderResponse
from vtf.eval.experiments import ExperimentService
from vtf.eval.storage import ExperimentStore


SAMPLE_DATA = REPO_ROOT / "data" / "sample"
PUBLIC_MODEL = {"provider": "groq", "model": "qwen/qwen3.8-27b"}


def _public_client(monkeypatch, tmp_path: Path) -> TestClient:
    monkeypatch.setenv("VTF_PUBLIC_DEMO", "true")
    return TestClient(create_app(data_dir=SAMPLE_DATA, experiment_dir=tmp_path / "runs", frontend_dist=tmp_path / "dist"))


def _public_request(**overrides):
    return {
        "models": [PUBLIC_MODEL],
        "task_selection": {"mode": "all"},
        "max_spend_usd": 0.05,
        **overrides,
    }


def test_public_demo_lists_groq_when_server_key_is_configured_without_returning_secret(monkeypatch, tmp_path: Path):
    secret = "test-groq-key-that-must-not-be-returned"
    monkeypatch.setenv("GROQ_API_KEY", secret)
    client = _public_client(monkeypatch, tmp_path)

    response = client.get("/api/experiments/config")
    assert response.status_code == 200
    payload = response.json()
    assert payload["public_demo"] is True
    assert payload["provider_available"] is True
    assert payload["providers"] == [{"provider": "groq", "models": [PUBLIC_MODEL["model"]], "supports_image_input": True}]
    assert payload["request_defaults"]["max_retries"] == 0
    assert payload["request_defaults"]["max_concurrency"] == 1
    assert secret not in response.text


def test_public_demo_reports_unavailable_without_groq_key_and_does_not_crash(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    client = _public_client(monkeypatch, tmp_path)

    config = client.get("/api/experiments/config")
    assert config.status_code == 200
    assert config.json()["provider_available"] is False
    assert "GROQ_API_KEY" in config.json()["availability_message"]

    unavailable = client.post("/api/experiments", json=_public_request())
    assert unavailable.status_code == 503
    assert unavailable.json()["detail"]["code"] == "provider_configuration_unavailable"
    assert "GROQ_API_KEY" not in unavailable.text


def test_public_experiment_limits_are_enforced_server_side(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("GROQ_API_KEY", "placeholder-server-key")
    client = _public_client(monkeypatch, tmp_path)

    estimate = client.post("/api/experiments/estimate", json=_public_request())
    assert estimate.status_code == 200
    assert estimate.json()["selected_task_count"] == 6
    assert estimate.json()["within_budget"] is True

    invalid_requests = [
        _public_request(max_retries=1),
        _public_request(max_concurrency=2),
        _public_request(models=[PUBLIC_MODEL, PUBLIC_MODEL]),
        _public_request(max_spend_usd=0.06),
        _public_request(task_selection={"mode": "all", "max_tasks": 7}),
        _public_request(models=[{"provider": "openai", "model": "gpt-4o-mini"}]),
    ]
    responses = [client.post("/api/experiments/estimate", json=body) for body in invalid_requests]
    assert all(response.status_code == 422 for response in responses)
    assert client.post("/api/experiments", json=_public_request(max_concurrency=2)).status_code == 422
    assert client.get("/api/experiments").status_code == 200


def test_public_mode_uses_checked_in_sample_even_if_generated_data_dir_is_unavailable(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("VTF_PUBLIC_DEMO", "true")
    monkeypatch.setenv("VTF_DATA_DIR", str(tmp_path / "missing-generated-dataset"))
    client = TestClient(create_app(experiment_dir=tmp_path / "runs", frontend_dist=tmp_path / "dist"))

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["mode"] == "sample"
    tasks = client.get("/api/tasks?limit=20").json()["items"]
    assert len(tasks) == 6
    estimate = client.post("/api/experiments/estimate", json=_public_request())
    assert estimate.status_code == 200
    assert estimate.json()["selected_task_count"] == 6


def test_public_experiment_creation_accepts_valid_sample_request_without_external_call(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("VTF_PUBLIC_DEMO", "true")
    monkeypatch.setenv("GROQ_API_KEY", "placeholder-server-key")

    class NoNetworkGroqAdapter:
        provider = "groq"
        model = PUBLIC_MODEL["model"]

        def ask_structured(self, image_path: Path, prompt: str) -> ProviderResponse:
            return ProviderResponse("Answer: 0", self.provider, self.model)

        def ask(self, image_path: Path, prompt: str) -> str:
            return self.ask_structured(image_path, prompt).text

    service = ExperimentService(
        data_dir=SAMPLE_DATA,
        store=ExperimentStore(tmp_path / "runs"),
        adapter_factory=lambda _spec: (NoNetworkGroqAdapter(), PUBLIC_MODEL["model"], 0.0),
        max_selected_tasks=6,
    )
    app = create_app(data_dir=SAMPLE_DATA, experiment_service=service, frontend_dist=tmp_path / "dist")

    async def do_not_schedule(run_id, request):
        return True

    app.state.schedule_experiment = do_not_schedule
    response = TestClient(app).post("/api/experiments", json=_public_request())
    assert response.status_code == 202
    assert len(response.json()["run"]["task_ids"]) == 6
    assert response.json()["run"]["selected_models"] == [PUBLIC_MODEL]


def test_public_demo_keeps_provider_settings_and_credentials_protected(monkeypatch, tmp_path: Path):
    client = _public_client(monkeypatch, tmp_path)
    responses = [
        client.get("/api/settings/providers"),
        client.put("/api/settings/providers/groq", json={"api_key": "not-a-real-key"}),
        client.delete("/api/settings/providers/groq"),
        client.post("/api/settings/providers/groq/test"),
    ]
    assert all(response.status_code == 403 for response in responses)
    assert all(response.json()["detail"]["code"] == "public_demo_read_only" for response in responses)
    assert all("not-a-real-key" not in response.text for response in responses)


def test_all_published_sample_task_image_urls_resolve_on_linux_and_are_root_relative(monkeypatch, tmp_path: Path):
    client = _public_client(monkeypatch, tmp_path)
    response = client.get("/api/tasks?limit=20")
    assert response.status_code == 200
    tasks = response.json()["items"]
    assert len(tasks) == 6
    assert {task["scene_id"] for task in tasks} == {"scene-100", "scene-101", "scene-102"}
    for task in tasks:
        image_url = task["image_url"]
        assert image_url.startswith("/api/images/")
        assert "\\" not in image_url
        image = client.get(image_url)
        assert image.status_code == 200
        assert image.headers["content-type"] == "image/png"
        assert image.content == (SAMPLE_DATA / "images" / f"{task['scene_id']}.png").read_bytes()


def test_public_demo_serves_spa_without_swallowing_api_or_asset_misses(tmp_path: Path, monkeypatch):
    client = _public_client(monkeypatch, tmp_path)
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><div id='root'></div>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('demo')", encoding="utf-8")
    client = TestClient(create_app(data_dir=SAMPLE_DATA, experiment_dir=tmp_path / "runs", frontend_dist=dist))

    assert client.get("/").status_code == 200
    assert client.get("/results").text == client.get("/").text
    assert client.get("/tasks").text == client.get("/").text
    assert client.get("/validation").text == client.get("/").text
    assert client.get("/assets/app.js").text == "console.log('demo')"
    assert client.get("/api/unknown").status_code == 404
    assert client.get("/api/images/not-present.png").status_code == 404
    assert client.get("/assets/missing.js").status_code == 404


def test_local_mode_keeps_experiment_and_provider_settings_routes_available(monkeypatch):
    monkeypatch.delenv("VTF_PUBLIC_DEMO", raising=False)
    app = create_app(data_dir=SAMPLE_DATA)

    async def loopback_client(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 12345)}
        await app(scope, receive, send)

    client = TestClient(loopback_client)
    assert client.get("/api/experiments/config").status_code == 200
    response = client.get("/api/settings/providers")
    assert response.status_code in {200, 503}
