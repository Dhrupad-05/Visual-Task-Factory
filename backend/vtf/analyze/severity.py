"""Severity-weighted model rankings and parameter-sensitivity checks."""

from numbers import Real
import re
from typing import Any

from vtf.schemas import Task


def _norm(val: object) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(val).lower()).strip()


def _matches(task: Task, predicted: object, target: object) -> bool:
    if isinstance(target, bool) or isinstance(predicted, bool):
        return bool(predicted) is bool(target) and type(predicted) is type(target)
    if task.answer_type == "numeric" and isinstance(target, Real) and isinstance(predicted, Real):
        return abs(float(predicted) - float(target)) <= (task.tolerance or 0.0)
    if task.answer_type in {"choice", "set", "text"}:
        return _norm(predicted) == _norm(target)
    return predicted == target


def _severity(task: Task, predicted: object, *, numeric_scale: float, distractor_penalty: float) -> float:
    if predicted is not None and _matches(task, predicted, task.reference_answer):
        return 0.0
    if (
        task.answer_type == "numeric"
        and isinstance(task.reference_answer, Real)
        and isinstance(predicted, Real)
        and not isinstance(predicted, bool)
    ):
        truth = float(task.reference_answer)
        error = 1.0 if truth == 0 else abs(float(predicted) - truth) / abs(truth)
        return min(1.0, error * numeric_scale)
    if predicted is not None and any(_matches(task, predicted, d) for d in task.distractors.values()):
        return distractor_penalty
    return 1.0


def rank_models(
    cases_by_model: dict[str, list[tuple[Task, object]]],
    *,
    numeric_scale: float = 1.0,
    distractor_penalty: float = 1.5,
) -> list[tuple[str, float]]:
    """Rank models by one-minus-mean severity under explicit constants."""

    if numeric_scale <= 0 or distractor_penalty <= 0:
        raise ValueError("severity constants must be positive")
    scores = {
        model: 1.0
        - sum(
            _severity(task, predicted, numeric_scale=numeric_scale, distractor_penalty=distractor_penalty)
            for task, predicted in cases
        )
        / len(cases)
        for model, cases in cases_by_model.items()
        if cases
    }
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def sensitivity_report(
    cases_by_model: dict[str, list[tuple[Task, object]]],
    *,
    numeric_scales: tuple[float, ...] = (0.5, 1.0, 2.0),
    distractor_penalties: tuple[float, ...] = (1.0, 1.5, 2.0),
) -> list[dict[str, Any]]:
    """Evaluate model ranking stability across severity parameter settings."""

    rows: list[dict[str, Any]] = []
    for n_scale in numeric_scales:
        for d_penalty in distractor_penalties:
            ranking = rank_models(
                cases_by_model, numeric_scale=n_scale, distractor_penalty=d_penalty
            )
            rows.append(
                {
                    "numeric_scale": n_scale,
                    "distractor_penalty": d_penalty,
                    "ranking": [{"name": name, "score": round(score, 4)} for name, score in ranking],
                    "order": [name for name, _ in ranking],
                }
            )
    return rows
