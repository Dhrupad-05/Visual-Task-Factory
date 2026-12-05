"""Stable content fingerprints for datasets and ordered evaluation task sets."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from vtf.schemas import Task

_FINGERPRINT_VERSION = "vtf-fingerprint-v1"


def _canonical_json(value: Any) -> bytes:
    """Serialize JSON-compatible values deterministically as UTF-8."""

    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fingerprint_dataset(path: Path) -> str:
    """Hash the exact bytes of a dataset artifact (for example dataset.jsonl)."""

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fingerprint_task_set(tasks: list[Task]) -> str:
    """Hash ordered task IDs, stable payload metadata, and image content hashes.

    Order is significant because run results are aligned to the resolved task
    order. Absolute and relative image paths are deliberately excluded; image
    bytes, question, answer contract, and task metadata identify the inputs.
    """

    identities: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for task in tasks:
        if task.task_id in seen_ids:
            raise ValueError(f"duplicate task ID in fingerprint input: {task.task_id}")
        seen_ids.add(task.task_id)
        if not task.image_path.is_file():
            raise FileNotFoundError(task.image_path)
        identities.append(
            {
                "task_id": task.task_id,
                "question": task.question,
                "image_sha256": _sha256(task.image_path.read_bytes()),
                "answer_type": task.answer_type,
                "reference_answer": task.reference_answer,
                "tolerance": task.tolerance,
                "choices": task.choices,
                "skill": task.skill,
                "subskill": task.subskill,
                "difficulty": task.difficulty,
                "prompt_version": _FINGERPRINT_VERSION,
            }
        )
    envelope = {"version": _FINGERPRINT_VERSION, "tasks": identities}
    return _sha256(_canonical_json(envelope))
