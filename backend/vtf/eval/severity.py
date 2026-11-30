"""Decision-impact severity scoring."""

from numbers import Real
import re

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


def severity_score(task: Task, predicted: object) -> float:
    """Return capped error severity, with distractor matches weighted higher."""

    truth = task.reference_answer
    if predicted is not None and _matches(task, predicted, truth):
        return 0.0
    if task.answer_type == "numeric" and isinstance(truth, Real) and isinstance(predicted, Real) and not isinstance(predicted, bool):
        truth_float = float(truth)
        if truth_float == 0:
            return 1.0
        return min(1.0, abs(float(predicted) - truth_float) / abs(truth_float))
    if predicted is not None and any(_matches(task, predicted, d) for d in task.distractors.values()):
        return 1.5
    return 1.0


def decision_weighted_accuracy(severities: list[float]) -> float:
    """Convert mean severity to a score where 1 is perfect."""

    if not severities:
        raise ValueError("severities must not be empty")
    return 1.0 - sum(severities) / len(severities)
