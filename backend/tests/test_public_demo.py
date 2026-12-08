from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from vtf.api import REPO_ROOT, create_app


def test_public_demo_blocks_experiment_and_provider_settings_routes(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("VTF_PUBLIC_DEMO", "true")
    client = TestClient(create_app(data_dir=REPO_ROOT / "data" / "sample", frontend_dist=tmp_path))
    experiment_payload = {
        "models": [{"provider": "openai", "model": "gpt-4o-mini"}],
        "max_spend_usd": 1.0,
    }

    responses = [
        client.get("/api/experiments/config"),
        client.post("/api/experiments/estimate", json=experiment_payload),
        client.post("/api/experiments", json=experiment_payload),
        client.get("/api/experiments"),
        client.get("/api/experiments/some-run-id"),
        client.delete("/api/experiments/some-run-id"),
        client.get("/api/settings/providers"),
        client.put("/api/settings/providers/openai", json={"api_key": "not-a-real-key"}),
        client.delete("/api/settings/providers/openai"),
        client.post("/api/settings/providers/openai/test"),
    ]

    assert all(response.status_code == 403 for response in responses)
    assert all(response.json()["detail"]["code"] == "public_demo_read_only" for response in responses)


def test_public_demo_serves_sample_api_and_images_and_spa_without_swallowing_misses(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("VTF_PUBLIC_DEMO", "true")
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><div id='root'></div>", encoding="utf-8")
    (assets / "app.js").write_text("console.log('demo')", encoding="utf-8")
    client = TestClient(create_app(data_dir=REPO_ROOT / "data" / "sample", frontend_dist=dist))

    assert client.get("/").status_code == 200
    assert client.get("/results").text == client.get("/").text
    assert client.get("/tasks").text == client.get("/").text
    assert client.get("/validation").text == client.get("/").text
    assert client.get("/assets/app.js").text == "console.log('demo')"

    health = client.get("/api/health")
    assert health.status_code == 200
    tasks = client.get("/api/tasks")
    assert tasks.status_code == 200
    task = tasks.json()["items"][0]
    image = client.get(task["image_url"])
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"

    assert client.get("/api/unknown").status_code == 404
    assert client.get("/api/images/not-present.png").status_code == 404
    assert client.get("/assets/missing.js").status_code == 404


def test_local_mode_keeps_experiment_and_provider_settings_routes_available(monkeypatch):
    monkeypatch.delenv("VTF_PUBLIC_DEMO", raising=False)
    app = create_app(data_dir=REPO_ROOT / "data" / "sample")

    async def loopback_client(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 12345)}
        await app(scope, receive, send)

    client = TestClient(loopback_client)

    assert client.get("/api/experiments/config").status_code == 200
    # Local settings retain their existing loopback policy and fail only if secure keyring is absent.
    response = client.get("/api/settings/providers")
    assert response.status_code in {200, 503}
