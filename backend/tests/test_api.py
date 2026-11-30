import json
from pathlib import Path

from fastapi.testclient import TestClient

from vtf.api import create_app


def _seed_data_dir(root: Path) -> None:
    (root / "images").mkdir(parents=True, exist_ok=True)
    # 1x1 valid PNG bytes
    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00"
        b"\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    (root / "images" / "scene-1.png").write_bytes(png_bytes)

    tasks = [
        {
            "task_id": "scene-1-reading",
            "image_path": "data/images/scene-1.png",
            "scene_id": "scene-1",
            "skill": "reading",
            "subskill": "exact_value",
            "question": "What is the value of Series 1 at Q1?",
            "answer_type": "numeric",
            "choices": None,
            "reference_answer": 42.5,
            "tolerance": 0.5,
            "difficulty": {"level": "easy", "chart_type": "bar", "axis_type": "log"},
            "validation": {"passed": True},
            "distractors": {"log_read_as_linear": 61.0},
            "pair_id": None,
            "variant_of": None,
            "factor_changed": None,
            "severity_params": {"trap_type": "exact_value", "scale": 1.0},
        },
        {
            "task_id": "scene-1-comparison",
            "image_path": "data/images/scene-1.png",
            "scene_id": "scene-1",
            "skill": "comparison",
            "subskill": "highest_at_x",
            "question": "Which series is highest at Q1?",
            "answer_type": "choice",
            "choices": ["Series 1", "Series 2"],
            "reference_answer": "Series 2",
            "tolerance": None,
            "difficulty": {"level": "hard", "chart_type": "line", "axis_type": "linear"},
            "validation": {"passed": True},
            "distractors": {"wrong_series": "Series 1"},
            "pair_id": "pair-1",
            "variant_of": "scene-0",
            "factor_changed": "axis_type",
            "severity_params": {"trap_type": "highest_at_x", "scale": 1.0},
        },
    ]
    (root / "dataset.jsonl").write_text(
        "\n".join(json.dumps(t) for t in tasks) + "\n", encoding="utf-8"
    )
    (root / "rejected.jsonl").write_text(
        json.dumps(
            {
                "task_id": "scene-99-reading",
                "image_path": "data/images/scene-1.png",
                "scene_id": "scene-99",
                "skill": "reading",
                "subskill": "exact_value",
                "question": "Rejected task?",
                "answer_type": "numeric",
                "reference_answer": 10.0,
                "tolerance": 0.5,
                "difficulty": {"level": "hard", "chart_type": "scatter", "axis_type": "linear"},
                "validation": {"passed": False, "reason": "box_out_of_canvas"},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (root / "summary.json").write_text(
        json.dumps({"generated": 3, "kept": 2, "rejected": 1, "rejection_rate": 1 / 3}),
        encoding="utf-8",
    )
    (root / "results.json").write_text(
        json.dumps({"policies": [{"name": "oracle", "kind": "policy", "accuracy": 1.0}], "models": []}),
        encoding="utf-8",
    )
    (root / "pairs.json").write_text(json.dumps({"summary": {"axis_type": {"pairs": 1}}, "items": []}), encoding="utf-8")
    (root / "failures.json").write_text(json.dumps({"by_model": {}, "examples": []}), encoding="utf-8")
    (root / "validation.json").write_text(
        json.dumps({"funnel": {"generated": 3, "kept": 2, "rejected": 1, "reasons": {"box_out_of_canvas": 1}}}),
        encoding="utf-8",
    )


def test_api_endpoints_and_filters(tmp_path: Path) -> None:
    _seed_data_dir(tmp_path)
    client = TestClient(create_app(data_dir=tmp_path))

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["artifacts"]["dataset.jsonl"] is True

    summary = client.get("/api/summary")
    assert summary.status_code == 200
    assert summary.json()["kept"] == 2

    all_kept = client.get("/api/tasks")
    assert all_kept.status_code == 200
    assert all_kept.json()["total"] == 2

    filtered = client.get("/api/tasks", params={"skill": "reading", "difficulty": "easy", "chart_type": "bar", "axis_type": "log"})
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["task_id"] == "scene-1-reading"

    rejected = client.get("/api/tasks", params={"status": "rejected"})
    assert rejected.status_code == 200
    assert rejected.json()["total"] == 1
    assert rejected.json()["items"][0]["task_id"] == "scene-99-reading"

    detail = client.get("/api/tasks/scene-1-reading")
    assert detail.status_code == 200
    assert detail.json()["reference_answer"] == 42.5

    missing = client.get("/api/tasks/does-not-exist")
    assert missing.status_code == 404

    results = client.get("/api/results")
    assert results.status_code == 200
    assert results.json()["policies"][0]["kind"] == "policy"
    assert results.json()["models"] == []

    assert client.get("/api/pairs").status_code == 200
    assert client.get("/api/failures").status_code == 200
    assert client.get("/api/validation").status_code == 200
    assert client.get("/api/spotcheck").status_code == 200

    img = client.get("/api/images/scene-1.png")
    assert img.status_code == 200
    assert img.headers["content-type"] == "image/png"


def test_api_live_score_and_cors(tmp_path: Path) -> None:
    _seed_data_dir(tmp_path)
    client = TestClient(create_app(data_dir=tmp_path))

    good = client.post("/api/score", json={"task_id": "scene-1-reading", "raw_text": "Answer: 42.5"})
    assert good.status_code == 200
    assert good.json()["correct"] is True
    assert good.json()["classification"] == "correct"
    assert good.json()["severity"] == 0.0

    wrong = client.post("/api/score", json={"task_id": "scene-1-reading", "raw_text": "Answer: 61.0"})
    assert wrong.status_code == 200
    assert wrong.json()["correct"] is False
    assert wrong.json()["classification"] == "log_read_as_linear"
    assert wrong.json()["severity"] > 0.0

    cors = client.options(
        "/api/summary",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert cors.status_code == 200
    assert cors.headers.get("access-control-allow-origin") == "http://localhost:5173"
