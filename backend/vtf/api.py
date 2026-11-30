"""Thin read-only FastAPI server for exported Visual Task Factory artifacts."""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from vtf.analyze.classify import classify_prediction
from vtf.eval.scorer import score_task
from vtf.eval.severity import severity_score
from vtf.schemas import Task

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def resolve_data_dir() -> tuple[Path, str]:
    """Resolve the active artifact directory, falling back to committed sample data."""

    env_dir = os.environ.get("VTF_DATA_DIR")
    if env_dir:
        path = Path(env_dir).expanduser().resolve()
        return path, "configured"
    primary = REPO_ROOT / "data"
    if (primary / "dataset.jsonl").exists():
        return primary, "primary"
    sample = primary / "sample"
    if (sample / "dataset.jsonl").exists():
        return sample, "sample"
    return primary, "empty"


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            stripped = line.strip()
            if stripped:
                rows.append(json.loads(stripped))
    return rows


def _image_url(row: dict[str, Any]) -> str:
    raw = str(row.get("image_path", ""))
    filename = Path(raw).name if raw else f"{row.get('scene_id', 'scene')}.png"
    return f"/api/images/{filename}"


def _enrich_task(row: dict[str, Any], status: str = "kept") -> dict[str, Any]:
    diff = row.get("difficulty") or {}
    enriched = dict(row)
    enriched.setdefault("chart_type", diff.get("chart_type", "unknown"))
    enriched.setdefault("axis_type", diff.get("axis_type", "linear"))
    enriched.setdefault("difficulty_level", diff.get("level", diff.get("difficulty_level", "medium")))
    enriched["status"] = row.get("status", status)
    enriched["image_url"] = _image_url(row)
    return enriched


class ScoreRequest(BaseModel):
    """Payload for live scoring against an exported task."""

    task_id: str
    raw_text: str


def create_app(data_dir: Path | None = None) -> FastAPI:
    """Create the FastAPI application serving exported artifacts from ``data_dir``."""

    app = FastAPI(title="Visual Task Factory API", version="0.1.0")
    raw_origins = os.environ.get(
        "VTF_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173",
    )
    origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    def get_dir() -> tuple[Path, str]:
        if data_dir is not None:
            return data_dir, "configured"
        return resolve_data_dir()

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        active_dir, mode = get_dir()
        files = [
            "dataset.jsonl",
            "summary.json",
            "results.json",
            "pairs.json",
            "failures.json",
            "validation.json",
        ]
        artifacts = {name: (active_dir / name).exists() for name in files}
        return {
            "status": "ok",
            "data_dir": str(active_dir),
            "mode": mode,
            "artifacts": artifacts,
        }

    @app.get("/api/summary")
    def summary() -> dict[str, Any]:
        active_dir, mode = get_dir()
        data = _read_json(active_dir / "summary.json", None)
        if data is not None:
            data = dict(data)
            data.setdefault("source_mode", mode)
            return data
        kept = _read_jsonl(active_dir / "dataset.jsonl")
        rejected = _read_jsonl(active_dir / "rejected.jsonl")
        total = len(kept) + len(rejected)
        return {
            "source_mode": mode,
            "generated": total,
            "kept": len(kept),
            "rejected": len(rejected),
            "rejection_rate": (len(rejected) / total) if total else 0.0,
            "reextraction_agreement": None,
            "models_run": 0,
            "policies_run": 0,
            "skill_counts": {},
            "difficulty_grid": {},
            "chart_counts": {},
            "axis_counts": {},
        }

    @app.get("/api/tasks")
    def list_tasks(
        skill: str | None = Query(default=None),
        difficulty: str | None = Query(default=None),
        chart_type: str | None = Query(default=None),
        axis_type: str | None = Query(default=None),
        status: str = Query(default="kept"),
        search: str | None = Query(default=None),
        limit: int = Query(default=250, ge=1, le=2000),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        active_dir, _ = get_dir()
        rows: list[dict[str, Any]] = []
        if status in {"kept", "all"}:
            rows.extend(_enrich_task(row, "kept") for row in _read_jsonl(active_dir / "dataset.jsonl"))
        if status in {"rejected", "all"}:
            rows.extend(_enrich_task(row, "rejected") for row in _read_jsonl(active_dir / "rejected.jsonl"))
        if skill:
            rows = [row for row in rows if row.get("skill") == skill]
        if difficulty:
            rows = [
                row
                for row in rows
                if str(row.get("difficulty_level", "")) == difficulty
                or str((row.get("difficulty") or {}).get("level", "")) == difficulty
            ]
        if chart_type:
            rows = [row for row in rows if str(row.get("chart_type", "")) == chart_type]
        if axis_type:
            rows = [row for row in rows if str(row.get("axis_type", "")) == axis_type]
        if search:
            needle = search.lower()
            rows = [
                row
                for row in rows
                if needle in str(row.get("task_id", "")).lower()
                or needle in str(row.get("question", "")).lower()
                or needle in str(row.get("skill", "")).lower()
                or needle in str(row.get("subskill", "")).lower()
            ]
        total = len(rows)
        items = rows[offset : offset + limit]
        return {"total": total, "limit": limit, "offset": offset, "items": items}

    @app.get("/api/tasks/{task_id}")
    def get_task(task_id: str) -> dict[str, Any]:
        active_dir, _ = get_dir()
        for fname, status_label in (("dataset.jsonl", "kept"), ("rejected.jsonl", "rejected")):
            for row in _read_jsonl(active_dir / fname):
                if row.get("task_id") == task_id:
                    return _enrich_task(row, status_label)
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")

    @app.get("/api/results")
    def results() -> dict[str, Any]:
        active_dir, _ = get_dir()
        return _read_json(
            active_dir / "results.json",
            {
                "policies": [],
                "models": [],
                "skill_model_matrix": [],
                "degradation_curves": {},
                "breakpoints": {},
                "note": "No evaluation results exported yet.",
            },
        )

    @app.get("/api/pairs")
    def pairs() -> dict[str, Any]:
        active_dir, _ = get_dir()
        return _read_json(active_dir / "pairs.json", {"summary": {}, "items": []})

    @app.get("/api/failures")
    def failures() -> dict[str, Any]:
        active_dir, _ = get_dir()
        return _read_json(
            active_dir / "failures.json",
            {"by_model": {}, "examples": [], "coverage": {}, "collision_rate": 0.0},
        )

    @app.get("/api/validation")
    def validation() -> dict[str, Any]:
        active_dir, _ = get_dir()
        return _read_json(
            active_dir / "validation.json",
            {
                "funnel": {"generated": 0, "kept": 0, "rejected": 0, "reasons": {}},
                "reextraction": {"agreement": None, "errors": []},
                "text_only_baseline": {},
                "golden_fixtures": [],
                "duplicates": {"checked": 0, "duplicates_found": 0},
            },
        )

    @app.get("/api/spotcheck")
    def spotcheck() -> dict[str, Any]:
        active_dir, _ = get_dir()
        csv_path = active_dir / "spotcheck.csv"
        if not csv_path.exists():
            return {"total": 0, "items": []}
        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            filename = Path(row.get("image_path", "")).name
            row["image_url"] = f"/api/images/{filename}" if filename else ""
        return {"total": len(rows), "items": rows}

    @app.post("/api/score")
    def score_live(payload: ScoreRequest) -> dict[str, Any]:
        active_dir, _ = get_dir()
        target_row: dict[str, Any] | None = None
        for row in _read_jsonl(active_dir / "dataset.jsonl"):
            if row.get("task_id") == payload.task_id:
                target_row = row
                break
        if target_row is None:
            raise HTTPException(status_code=404, detail=f"Task {payload.task_id} not found")
        task = Task.model_validate(
            {k: v for k, v in target_row.items() if k in Task.model_fields}
        )
        scored = score_task(task, payload.raw_text)
        classified = classify_prediction(task, payload.raw_text)
        severity = severity_score(task, scored.parsed)
        return {
            "task_id": task.task_id,
            "answer_type": task.answer_type,
            "reference_answer": task.reference_answer,
            "tolerance": task.tolerance,
            "distractors": task.distractors,
            "raw_text": payload.raw_text,
            "parsed": scored.parsed,
            "correct": scored.correct,
            "format_failure": scored.format_failure,
            "classification": classified.label,
            "severity": severity,
        }

    @app.get("/api/images/{filename}")
    @app.get("/data/images/{filename}")
    def get_image(filename: str) -> FileResponse:
        if "/" in filename or "\\" in filename or ".." in filename:
            raise HTTPException(status_code=400, detail="Invalid filename")
        active_dir, _ = get_dir()
        image_path = active_dir / "images" / filename
        if not image_path.is_file():
            raise HTTPException(status_code=404, detail=f"Image {filename} not found")
        return FileResponse(image_path, media_type="image/png")

    return app


app = create_app()
