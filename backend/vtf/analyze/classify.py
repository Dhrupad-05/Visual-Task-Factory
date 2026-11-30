"""Misconception classification against stored distractor answers."""

from dataclasses import dataclass
from numbers import Real
import re
from typing import Any

from vtf.eval.scorer import score_task
from vtf.schemas import Task


@dataclass(frozen=True)
class Classification:
    """One prediction's failure label."""

    label: str
    parsed: object | None


def _normalize(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()


def classify_prediction(
    task: Task, raw_text: str, *, require_answer_prefix: bool = False
) -> Classification:
    """Label correct, format-failure, nearest distractor within tolerance, ambiguous, or other."""

    scored = score_task(task, raw_text, require_answer_prefix=require_answer_prefix)
    if scored.format_failure:
        return Classification("format_failure", None)
    if scored.correct:
        return Classification("correct", scored.parsed)
    parsed = scored.parsed
    tolerance = task.tolerance or 0.0
    numeric_matches: list[tuple[float, str]] = []
    text_matches: list[str] = []
    for label, distractor in task.distractors.items():
        if isinstance(parsed, Real) and not isinstance(parsed, bool) and isinstance(distractor, Real):
            distance = abs(float(parsed) - float(distractor))
            if distance <= tolerance:
                numeric_matches.append((distance, label))
        elif _normalize(parsed) == _normalize(distractor):
            text_matches.append(label)
    if numeric_matches:
        if len(numeric_matches) > 1:
            return Classification("ambiguous", parsed)
        return Classification(numeric_matches[0][1], parsed)
    if len(text_matches) == 1:
        return Classification(text_matches[0], parsed)
    if len(text_matches) > 1:
        return Classification("ambiguous", parsed)
    return Classification("other", parsed)


def summarize_failures(
    tasks: list[Task],
    predictions_by_model: dict[str, tuple[str, list[str]]],
) -> dict[str, Any]:
    """Summarize misconception counts, explained coverage, and collision rates across models."""

    by_model: dict[str, Any] = {}
    examples: list[dict[str, Any]] = []
    coverage: dict[str, float] = {}

    total_candidates = sum(int(t.validation.get("distractor_candidates", len(t.distractors))) for t in tasks)
    total_collisions = sum(int(t.validation.get("distractor_collisions", 0)) for t in tasks)
    collision_rate = round(total_collisions / total_candidates, 4) if total_candidates else 0.0

    for model_name, (kind, raw_texts) in predictions_by_model.items():
        counts: dict[str, int] = {}
        wrong_total = 0
        explained_count = 0
        for task, raw_text in zip(tasks, raw_texts):
            res = classify_prediction(task, raw_text)
            if res.label == "correct":
                continue
            wrong_total += 1
            counts[res.label] = counts.get(res.label, 0) + 1
            if res.label not in {"other", "format_failure", "ambiguous"}:
                explained_count += 1
            if len(examples) < 60:
                examples.append(
                    {
                        "model": model_name,
                        "kind": kind,
                        "task_id": task.task_id,
                        "question": task.question,
                        "image_url": f"/api/images/{task.image_path.name}",
                        "reference_answer": task.reference_answer,
                        "raw_text": raw_text,
                        "parsed": res.parsed,
                        "classification": res.label,
                        "matched_distractor": task.distractors.get(res.label),
                    }
                )
        rate = round(explained_count / wrong_total, 4) if wrong_total else 1.0
        coverage[model_name] = rate
        by_model[model_name] = {
            "kind": kind,
            "wrong_total": wrong_total,
            "explained_count": explained_count,
            "explained_rate": rate,
            "counts": counts,
        }

    return {
        "by_model": by_model,
        "examples": examples,
        "coverage": coverage,
        "collision_rate": collision_rate,
    }
