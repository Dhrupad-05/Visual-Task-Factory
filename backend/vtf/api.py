"""FastAPI server for Visual Task Factory data and local provider settings."""

from __future__ import annotations

import asyncio
import csv
import ipaddress
import json
import logging
import os
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from starlette.requests import Request

from vtf.analyze.classify import classify_prediction
from vtf.eval.experiments import BudgetRejected, ExperimentError, ExperimentService
from vtf.eval.adapters import MODEL_CAPABILITIES, build_real_adapter
from vtf.eval.schemas import ExperimentRequest
from vtf.eval.scorer import score_task
from vtf.eval.severity import severity_score
from vtf.eval.storage import ExperimentStore
from vtf.provider_credentials import (
    CredentialStorageUnavailable,
    CredentialStore,
    KeyringCredentialStore,
)
from vtf.provider_settings import ProviderSettingsError, ProviderSettingsService
from vtf.schemas import Task

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
logger = logging.getLogger(__name__)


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
    # Dataset exports can originate on Windows and persist backslash paths.
    # Normalize separators before taking a basename on Linux/Render.
    filename = Path(raw.replace("\\", "/")).name if raw else f"{row.get('scene_id', 'scene')}.png"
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


class ProviderCredentialRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    api_key: str = Field(min_length=1, max_length=4096)

    @field_validator("api_key")
    @classmethod
    def key_must_not_be_whitespace(cls, value: str) -> str:
        if not value.strip() or any(ord(character) < 32 or ord(character) == 127 for character in value):
            raise ValueError("API key must be non-empty and contain no control characters")
        return value


class _EnvironmentOnlyCredentialStore:
    """Prevent host keyring credentials from taking precedence in public mode."""

    def get(self, provider: str) -> str | None:
        return None

    def set(self, provider: str, api_key: str) -> None:
        raise CredentialStorageUnavailable("Credential management is disabled in public demo mode.")

    def delete(self, provider: str) -> None:
        raise CredentialStorageUnavailable("Credential management is disabled in public demo mode.")


PUBLIC_DEMO_MAX_TASKS = 6
PUBLIC_DEMO_MAX_SPEND_USD = 0.05
PUBLIC_DEMO_PROVIDER = "groq"
PUBLIC_DEMO_MODEL = "qwen/qwen3.8-27b"


def create_app(
    data_dir: Path | None = None,
    *,
    experiment_service: ExperimentService | None = None,
    experiment_dir: Path | None = None,
    credential_store: CredentialStore | None = None,
    provider_settings_service: ProviderSettingsService | None = None,
    frontend_dist: Path | None = None,
) -> FastAPI:
    """Create the FastAPI application serving exported artifacts from ``data_dir``."""

    app = FastAPI(title="Visual Task Factory API", version="0.1.0")
    public_demo = os.environ.get("VTF_PUBLIC_DEMO", "").strip().lower() in {"1", "true", "yes", "on"}
    app.state.public_demo = public_demo
    dist_dir = (frontend_dist or (REPO_ROOT / "frontend" / "dist")).resolve()

    @app.middleware("http")
    async def block_public_demo_mutations(request: Request, call_next):
        path = request.url.path
        if public_demo and (
            path == "/api/settings/providers"
            or path.startswith("/api/settings/providers/")
        ):
            return JSONResponse(
                status_code=403,
                content={
                    "detail": {
                        "code": "public_demo_read_only",
                        "message": "Provider settings and credential management are disabled in public demo mode.",
                    }
                },
            )
        return await call_next(request)
    raw_origins = os.environ.get(
        "VTF_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173",
    )
    origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    def get_dir() -> tuple[Path, str]:
        if public_demo:
            # Public deployments ship only the checked-in benchmark fixtures.
            # Do not let an absent/misconfigured generated-data directory hide them.
            sample_dir = REPO_ROOT / "data" / "sample"
            return sample_dir, "sample"
        if data_dir is not None:
            return data_dir, "configured"
        return resolve_data_dir()

    active_dir, _ = get_dir()
    provider_credential_store = credential_store or KeyringCredentialStore()
    experiment_credential_store = (
        _EnvironmentOnlyCredentialStore() if public_demo else provider_credential_store
    )
    provider_settings = provider_settings_service or ProviderSettingsService(provider_credential_store)
    if experiment_service is None:
        configured_experiments = experiment_dir or Path(
            os.environ.get("VTF_EXPERIMENTS_DIR", active_dir / "experiments")
        ).expanduser()
        experiment_store = ExperimentStore(configured_experiments.resolve())
        experiment_service = ExperimentService(
            data_dir=active_dir,
            store=experiment_store,
            adapter_factory=partial(build_real_adapter, credential_store=experiment_credential_store),
            max_selected_tasks=PUBLIC_DEMO_MAX_TASKS if public_demo else None,
        )
    else:
        experiment_store = experiment_service.store

    app.state.experiment_store = experiment_store
    app.state.experiment_service = experiment_service
    app.state.provider_settings_service = provider_settings
    app.state._experiment_tasks = {}
    app.state._experiment_schedule_lock = asyncio.Lock()
    # Runs execute serially across experiments; each service execution applies
    # its own shared model/task concurrency limit and spend reservations.
    app.state._experiment_execution_lock = asyncio.Lock()

    async def persist_background_failure(run_id: str, error: Exception) -> None:
        try:
            run = experiment_store.get_run(run_id)
            outcomes = experiment_store.list_outcomes(run_id)
            successes = sum(outcome.status == "succeeded" for outcome in outcomes)
            if isinstance(error, BudgetRejected) and successes == 0:
                status = "budget_exhausted"
                category = "BudgetRejected"
                safe_message = "run budget rejected remaining work"
            else:
                status = "completed_with_errors" if successes else "failed"
                category = type(error).__name__ if isinstance(error, ExperimentError) else "ExecutionError"
                safe_message = "background experiment execution failed"
            updated = run.model_copy(update={
                "run_status": status,
                "updated_at": datetime.now(UTC),
                "error_summary": (run.error_summary + [{"type": category, "message": safe_message}])[:50],
            })
            experiment_store.update_run(updated)
        except Exception:
            # Never log exception text or traceback; a lower-level provider
            # exception might contain credential-bearing request details.
            logger.error("failed to persist terminal state for experiment %s", run_id)

    async def schedule_experiment(run_id: str, request: ExperimentRequest) -> bool:
        async with app.state._experiment_schedule_lock:
            current = app.state._experiment_tasks.get(run_id)
            if current is not None and not current.done():
                return False
            try:
                existing = experiment_store.get_run(run_id)
            except (FileNotFoundError, ValueError):
                return False
            if existing.run_status not in {"queued", "running"}:
                return False
            experiment_store.save_request(run_id, request)

            async def execute_background() -> None:
                try:
                    async with app.state._experiment_execution_lock:
                        await experiment_service.execute(run_id, request)
                except Exception as exc:
                    logger.error("experiment %s ended with %s", run_id, type(exc).__name__)
                    await persist_background_failure(run_id, exc)
                finally:
                    if app.state._experiment_tasks.get(run_id) is asyncio.current_task():
                        app.state._experiment_tasks.pop(run_id, None)

            app.state._experiment_tasks[run_id] = asyncio.create_task(
                execute_background(), name=f"vtf-experiment-{run_id}"
            )
            return True

    app.state.schedule_experiment = schedule_experiment

    @app.on_event("startup")
    async def recover_experiments() -> None:
        """Resume queued/interrupted runs when their validated request exists."""
        for run in experiment_store.list_runs(limit=10_000):
            if run.run_status not in {"queued", "running"}:
                continue
            request = experiment_store.get_request(run.run_id)
            if request is None:
                await persist_background_failure(
                    run.run_id, ExperimentError("recovery request is unavailable")
                )
                continue
            await schedule_experiment(run.run_id, request)

    def experiment_http_error(error: ExperimentError) -> HTTPException:
        if isinstance(error, BudgetRejected):
            return HTTPException(status_code=409, detail={"code": "budget_rejected", "message": "Estimated spend exceeds the configured run budget."})
        message = str(error).lower()
        if "api key is not configured" in message:
            return HTTPException(status_code=503, detail={"code": "provider_configuration_unavailable", "message": "Required provider configuration is unavailable."})
        if "dataset" in message or "images are unavailable" in message or "task inputs are incomplete" in message:
            return HTTPException(status_code=503, detail={"code": "dataset_unavailable", "message": "The selected generated dataset or task images are unavailable."})
        if any(term in message for term in ("unknown task ids", "task selection resolved", "exceed max_tasks")):
            return HTTPException(status_code=422, detail={"code": "invalid_task_selection", "message": str(error)[:500]})
        return HTTPException(status_code=422, detail={"code": "invalid_experiment", "message": str(error)[:500]})

    def validate_experiment_request(request: ExperimentRequest) -> ExperimentRequest:
        if not public_demo:
            return request
        if len(request.models) != 1 or any(
            item.provider != PUBLIC_DEMO_PROVIDER or item.model != PUBLIC_DEMO_MODEL
            for item in request.models
        ):
            raise HTTPException(status_code=422, detail={
                "code": "public_demo_model_limit",
                "message": f"Public experiments support only {PUBLIC_DEMO_PROVIDER}:{PUBLIC_DEMO_MODEL}.",
            })
        if request.max_retries != 0 or request.max_concurrency != 1:
            raise HTTPException(status_code=422, detail={
                "code": "public_demo_execution_limit",
                "message": "Public experiments require zero retries and concurrency of one.",
            })
        if (request.task_selection.max_tasks or 0) > PUBLIC_DEMO_MAX_TASKS:
            raise HTTPException(status_code=422, detail={
                "code": "public_demo_task_limit",
                "message": f"Public experiments are limited to {PUBLIC_DEMO_MAX_TASKS} tasks.",
            })
        if request.max_spend_usd > PUBLIC_DEMO_MAX_SPEND_USD:
            raise HTTPException(status_code=422, detail={
                "code": "public_demo_budget_limit",
                "message": f"Public experiment budgets cannot exceed ${PUBLIC_DEMO_MAX_SPEND_USD:.2f}.",
            })
        return request

    def parse_experiment_request(payload: dict[str, Any]) -> ExperimentRequest:
        # Public defaults are safer while explicitly larger client values are rejected.
        if public_demo:
            payload = dict(payload)
            payload.setdefault("max_retries", 0)
            payload.setdefault("max_concurrency", 1)
            selection = payload.get("task_selection")
            if selection is None:
                selection = {"mode": "all"}
            if isinstance(selection, dict):
                selection = dict(selection)
                selection.setdefault("max_tasks", PUBLIC_DEMO_MAX_TASKS)
                payload["task_selection"] = selection
        try:
            parsed = ExperimentRequest.model_validate(payload)
        except ValidationError:
            raise
        return validate_experiment_request(parsed)

    def require_local_settings_request(request: Request, *, require_origin: bool) -> None:
        peer = request.client.host if request.client else ""
        try:
            if not ipaddress.ip_address(peer).is_loopback:
                raise ValueError
        except ValueError:
            raise HTTPException(status_code=403, detail={"code": "local_only", "message": "Provider settings are available only to local clients."}) from None
        if not require_origin:
            return
        origin = request.headers.get("origin")
        try:
            parsed = urlsplit(origin or "")
            local_origin = parsed.scheme in {"http", "https"} and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        except ValueError:
            local_origin = False
        if not origin or origin not in origins or not local_origin:
            raise HTTPException(status_code=403, detail={"code": "origin_not_allowed", "message": "Provider settings require an allowed local browser origin."})

    def provider_settings_http_error(error: Exception) -> HTTPException:
        if isinstance(error, CredentialStorageUnavailable):
            return HTTPException(status_code=503, detail={"code": "secure_storage_unavailable", "message": str(error)})
        message = str(error)
        if "unsupported provider" in message:
            return HTTPException(status_code=404, detail={"code": "unsupported_provider", "message": "This provider is not supported."})
        if "non-empty" in message or "must not be empty" in message:
            return HTTPException(status_code=422, detail={"code": "invalid_credential", "message": "Provide a non-empty API key."})
        if "No credential is configured" in message:
            return HTTPException(status_code=409, detail={"code": "credential_not_configured", "message": "Configure a website or environment credential before testing."})
        return HTTPException(status_code=422, detail={"code": "provider_settings_error", "message": message[:500]})

    @app.get("/api/experiments/config")
    def experiment_config() -> dict[str, Any]:
        groq_available = bool(os.environ.get("GROQ_API_KEY", "").strip())
        providers = (
            [{"provider": PUBLIC_DEMO_PROVIDER, "models": [PUBLIC_DEMO_MODEL], "supports_image_input": True}]
            if public_demo
            else [
                {"provider": provider, "models": sorted(models), "supports_image_input": True}
                for provider, models in sorted(MODEL_CAPABILITIES.items())
            ]
        )
        return {
            "providers": providers,
            "public_demo": public_demo,
            "provider_available": groq_available if public_demo else None,
            "availability_message": None if groq_available or not public_demo else "Live model testing is unavailable because the server has no GROQ_API_KEY configured.",
            "request_defaults": {
                "timeout_seconds": ExperimentRequest.model_fields["timeout_seconds"].default,
                "max_retries": 0 if public_demo else ExperimentRequest.model_fields["max_retries"].default,
                "max_concurrency": 1 if public_demo else ExperimentRequest.model_fields["max_concurrency"].default,
            },
            "request_schema_limits": {
                "max_models": 1 if public_demo else 8,
                "max_tasks": PUBLIC_DEMO_MAX_TASKS if public_demo else 2000,
                "max_concurrency": {"minimum": 1, "maximum": 1 if public_demo else 16},
                "max_spend_usd": {"minimum_exclusive": 0, "maximum": PUBLIC_DEMO_MAX_SPEND_USD if public_demo else 1000},
                "timeout_seconds": {"minimum_exclusive": 0, "maximum": 300},
                "max_retries": {"minimum": 0, "maximum": 0 if public_demo else 5},
            },
        }

    @app.get("/api/settings/providers")
    def provider_settings_list(request: Request) -> dict[str, object]:
        require_local_settings_request(request, require_origin=False)
        try:
            return provider_settings.statuses()
        except CredentialStorageUnavailable as exc:
            raise provider_settings_http_error(exc) from None

    @app.put("/api/settings/providers/{provider}")
    async def provider_settings_save(provider: str, request: Request) -> dict[str, object]:
        require_local_settings_request(request, require_origin=True)
        try:
            payload = await request.json()
        except (ValueError, json.JSONDecodeError):
            raise HTTPException(status_code=422, detail={"code": "invalid_credential", "message": "Request body must be valid JSON."}) from None
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail={"code": "invalid_credential", "message": "Provide a non-empty API key."})
        try:
            credential_request = ProviderCredentialRequest.model_validate(payload)
        except ValidationError:
            raise HTTPException(status_code=422, detail={"code": "invalid_credential", "message": "Provide a non-empty API key."}) from None
        try:
            return provider_settings.save(provider, credential_request.api_key)
        except (ProviderSettingsError, CredentialStorageUnavailable) as exc:
            raise provider_settings_http_error(exc) from None

    @app.delete("/api/settings/providers/{provider}")
    def provider_settings_delete(provider: str, request: Request) -> dict[str, object]:
        require_local_settings_request(request, require_origin=True)
        try:
            return provider_settings.delete(provider)
        except (ProviderSettingsError, CredentialStorageUnavailable) as exc:
            raise provider_settings_http_error(exc) from None

    @app.post("/api/settings/providers/{provider}/test")
    def provider_settings_test(provider: str, request: Request) -> dict[str, object]:
        require_local_settings_request(request, require_origin=True)
        try:
            return provider_settings.test(provider)
        except (ProviderSettingsError, CredentialStorageUnavailable) as exc:
            raise provider_settings_http_error(exc) from None

    @app.post("/api/experiments/estimate")
    async def estimate_experiment(request: Request) -> dict[str, Any]:
        try:
            payload = await request.json()
        except (ValueError, json.JSONDecodeError):
            raise HTTPException(status_code=422, detail={"code": "invalid_request", "message": "Request body must be valid JSON."}) from None
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail={"code": "invalid_request", "message": "Request body must be a JSON object."})
        try:
            estimate_request = parse_experiment_request(payload)
        except ValidationError as exc:
            safe_errors = [
                {"loc": list(item.get("loc", ())), "msg": item.get("msg", "invalid value"), "type": item.get("type", "value_error")}
                for item in exc.errors(include_input=False, include_context=False)
            ]
            raise HTTPException(status_code=422, detail=safe_errors) from None
        try:
            return await asyncio.to_thread(experiment_service.estimate, estimate_request)
        except ExperimentError as exc:
            raise experiment_http_error(exc) from None

    @app.post("/api/experiments", status_code=202)
    async def create_experiment(request: Request) -> dict[str, Any]:
        """Validate and persist a run, then schedule its execution asynchronously."""
        try:
            payload = await request.json()
        except (ValueError, json.JSONDecodeError):
            raise HTTPException(status_code=422, detail={"code": "invalid_request", "message": "Request body must be valid JSON."}) from None
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail={"code": "invalid_request", "message": "Request body must be a JSON object."})
        try:
            experiment_request = parse_experiment_request(payload)
        except ValidationError as exc:
            # Pydantic's raw errors can include the submitted input. Return only
            # structural validation details so an extra secret field is never echoed.
            safe_errors = [
                {"loc": list(item.get("loc", ())), "msg": item.get("msg", "invalid value"), "type": item.get("type", "value_error")}
                for item in exc.errors(include_input=False, include_context=False)
            ]
            raise HTTPException(status_code=422, detail=safe_errors) from None
        try:
            run = await asyncio.to_thread(experiment_service.create_run, experiment_request)
            experiment_store.save_request(run.run_id, experiment_request)
        except BudgetRejected as exc:
            raise experiment_http_error(exc) from None
        except ExperimentError as exc:
            raise experiment_http_error(exc) from None
        except Exception:
            logger.error("experiment request could not be persisted")
            raise HTTPException(status_code=500, detail={"code": "experiment_storage_error", "message": "Experiment could not be persisted."}) from None
        if not await schedule_experiment(run.run_id, experiment_request):
            await persist_background_failure(run.run_id, ExperimentError("experiment scheduling failed"))
            raise HTTPException(status_code=500, detail={"code": "experiment_schedule_error", "message": "Experiment could not be scheduled."})
        return {"run": run.model_dump(mode="json")}

    @app.get("/api/experiments")
    def list_experiments(
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        all_runs = experiment_store.list_runs(limit=10_000)
        return {
            "total": len(all_runs),
            "limit": limit,
            "offset": offset,
            "items": [run.model_dump(mode="json") for run in all_runs[offset : offset + limit]],
        }

    @app.get("/api/experiments/{run_id}")
    def get_experiment(run_id: str) -> dict[str, Any]:
        try:
            run = experiment_store.get_run(run_id)
        except (FileNotFoundError, ValueError):
            raise HTTPException(status_code=404, detail="Experiment run not found.") from None
        outcomes = experiment_store.list_outcomes(run_id)
        model_order = {
            (model.provider, model.model): index
            for index, model in enumerate(run.selected_models)
        }
        task_order = {task_id: index for index, task_id in enumerate(run.task_ids)}
        outcomes.sort(key=lambda item: (
            model_order.get((item.provider, item.model), len(model_order)),
            task_order.get(item.task_id, len(task_order)),
        ))
        return {
            "run": run.model_dump(mode="json"),
            "outcomes": [outcome.model_dump(mode="json") for outcome in outcomes],
        }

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

    if dist_dir.is_dir():
        @app.get("/", include_in_schema=False)
        def frontend_index() -> FileResponse:
            index_path = dist_dir / "index.html"
            if not index_path.is_file():
                raise HTTPException(status_code=404, detail="Frontend build is unavailable")
            return FileResponse(index_path, media_type="text/html")

        @app.get("/{frontend_path:path}", include_in_schema=False)
        def frontend_files_or_spa(frontend_path: str) -> FileResponse:
            # API and data paths must never turn into the SPA document on a miss.
            if frontend_path == "api" or frontend_path.startswith("api/") or frontend_path == "data" or frontend_path.startswith("data/"):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (dist_dir / frontend_path).resolve()
            try:
                candidate.relative_to(dist_dir)
            except ValueError:
                raise HTTPException(status_code=404, detail="Not found") from None
            if candidate.is_file():
                return FileResponse(candidate)
            # Browser navigation paths without a file extension are SPA routes.
            if Path(frontend_path).name and "." not in Path(frontend_path).name:
                index_path = dist_dir / "index.html"
                if index_path.is_file():
                    return FileResponse(index_path, media_type="text/html")
            raise HTTPException(status_code=404, detail="Not found")

    return app


app = create_app()
