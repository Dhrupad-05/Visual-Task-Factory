"""Atomic, restart-safe local storage for experiment runs and outcomes."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import threading
import uuid
from typing import Any

from vtf.eval.schemas import ExperimentRequest, ExperimentRun, TaskRunResult

_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}")
_KEY_RE = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|AIza[A-Za-z0-9_-]{20,})\b")
_HEADER_RE = re.compile(r"(?i)(x-api-key|api[_ -]?key|authorization)\s*[:=]\s*[^\s,;]+")


class RunStorageError(RuntimeError):
    """Safe, non-sensitive storage error."""


def _sanitize(value: Any) -> Any:
    if isinstance(value, str):
        sanitized = _BEARER_RE.sub("[REDACTED]", value)
        sanitized = _KEY_RE.sub("[REDACTED]", sanitized)
        sanitized = _HEADER_RE.sub(r"\1=[REDACTED]", sanitized)
        for name, secret in os.environ.items():
            if name.endswith("API_KEY") and len(secret) >= 8:
                sanitized = sanitized.replace(secret, "[REDACTED]")
        return sanitized[:32_000]
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    if isinstance(value, dict):
        return {
            str(key): _sanitize(item)
            for key, item in value.items()
            if not any(secret in str(key).lower() for secret in ("api_key", "apikey", "authorization", "auth_header"))
        }
    return value


class ExperimentStore:
    """Persist run metadata and one atomic JSON file per model/task outcome.

    Corrupt or incomplete outcome records are ignored during listing; they do
    not prevent valid run metadata or other task records from being recovered.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    @staticmethod
    def _json_bytes(value: Any) -> bytes:
        return (json.dumps(_sanitize(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")

    def _atomic_write(self, path: Path, value: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("xb") as handle:
                handle.write(self._json_bytes(value))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except OSError as exc:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise RunStorageError("could not persist experiment record") from exc

    def _run_dir(self, run_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", run_id):
            raise ValueError("invalid run ID")
        return self.root / run_id

    def create_run(self, run: ExperimentRun) -> ExperimentRun:
        with self._lock:
            run_dir = self._run_dir(run.run_id)
            if run_dir.exists():
                raise FileExistsError("run ID already exists")
            self._atomic_write(run_dir / "run.json", run.model_dump(mode="json"))
            (run_dir / "outcomes").mkdir(exist_ok=True)
            return run

    def update_run(self, run: ExperimentRun) -> ExperimentRun:
        with self._lock:
            path = self._run_dir(run.run_id) / "run.json"
            if not path.is_file():
                raise FileNotFoundError("run not found")
            self._atomic_write(path, run.model_dump(mode="json"))
            return run

    def save_request(self, run_id: str, request: ExperimentRequest) -> None:
        """Persist validated, secret-free execution settings for restart recovery."""
        with self._lock:
            run_dir = self._run_dir(run_id)
            if not (run_dir / "run.json").is_file():
                raise FileNotFoundError("run not found")
            self._atomic_write(run_dir / "request.json", request.model_dump(mode="json"))

    def get_request(self, run_id: str) -> ExperimentRequest | None:
        """Load a recovery manifest, returning None when absent or malformed."""
        path = self._run_dir(run_id) / "request.json"
        try:
            return ExperimentRequest.model_validate_json(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, json.JSONDecodeError, ValueError):
            return None

    def get_run(self, run_id: str) -> ExperimentRun:
        with self._lock:
            path = self._run_dir(run_id) / "run.json"
            try:
                return ExperimentRun.model_validate_json(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                raise FileNotFoundError("run not found") from None
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                raise RunStorageError("run metadata is missing or malformed") from exc

    def list_runs(self, *, limit: int = 100, offset: int = 0) -> list[ExperimentRun]:
        if limit < 1 or offset < 0:
            raise ValueError("limit must be positive and offset non-negative")
        records: list[ExperimentRun] = []
        for child in self.root.iterdir():
            if not child.is_dir():
                continue
            try:
                records.append(self.get_run(child.name))
            except (FileNotFoundError, RunStorageError, ValueError):
                continue
        records.sort(key=lambda item: (item.created_at, item.run_id), reverse=True)
        return records[offset : offset + limit]

    @staticmethod
    def outcome_key(result: TaskRunResult) -> str:
        identity = f"{result.model}\0{result.task_id}".encode("utf-8")
        return hashlib.sha256(identity).hexdigest()

    def put_outcome(self, result: TaskRunResult) -> TaskRunResult:
        with self._lock:
            run_dir = self._run_dir(result.run_id)
            if not (run_dir / "run.json").is_file():
                raise FileNotFoundError("run not found")
            path = run_dir / "outcomes" / f"{self.outcome_key(result)}.json"
            self._atomic_write(path, result.model_dump(mode="json"))
            return result

    def list_outcomes(self, run_id: str) -> list[TaskRunResult]:
        with self._lock:
            directory = self._run_dir(run_id) / "outcomes"
            if not directory.exists():
                return []
            records: list[TaskRunResult] = []
            for path in sorted(directory.glob("*.json")):
                try:
                    outcome = TaskRunResult.model_validate_json(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError, ValueError):
                    # Atomic writes mean this is normally a manually damaged file.
                    # Ignoring it leaves the corresponding call pending on resume.
                    continue
                if outcome.run_id == run_id:
                    records.append(outcome)
            return records
