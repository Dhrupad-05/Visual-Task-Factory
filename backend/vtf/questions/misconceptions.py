"""Spec-derived misconception answers and collision filtering."""

from typing import Any

from vtf.questions.answers import (
    answer_percent_change,
    answer_reading,
    misconception_dual_axis_confusion,
    misconception_log_read_as_linear,
    misconception_stacked_cumulative,
)
from vtf.schemas import SceneSpec, Task


def _close(left: Any, right: Any, tolerance: float) -> bool:
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return abs(float(left) - float(right)) <= tolerance
    return left == right


def filter_distractors(truth: Any, candidates: dict[str, Any], tolerance: float) -> dict[str, Any]:
    """Drop distractors indistinguishable from truth or earlier distractors."""

    retained: dict[str, Any] = {}
    for name, candidate in candidates.items():
        if _close(candidate, truth, tolerance):
            continue
        if any(_close(candidate, prior, tolerance) for prior in retained.values()):
            continue
        retained[name] = candidate
    return retained


def compute_distractor_candidates(scene: SceneSpec, task: Task) -> dict[str, Any]:
    """Compute unfiltered candidate misconception answers for a generated task."""

    params = task.difficulty
    panel_index = int(params.get("panel_index", 0))
    series_index = int(params.get("series_index", 0))
    point_index = int(params.get("point_index", 0))
    panel = scene.panels[panel_index]
    candidates: dict[str, Any] = {}
    numeric = task.answer_type == "numeric"

    if numeric and task.subskill == "exact_value" and panel.axes.y_type == "log":
        candidates["log_read_as_linear"] = misconception_log_read_as_linear(
            scene, series_index=series_index, point_index=point_index, panel_index=panel_index
        )
    if (
        numeric
        and task.subskill == "exact_value"
        and scene.chart_type == "dual_axis"
        and panel.axes.dual_axis
        and panel.axes.right_y_min is not None
    ):
        candidates["dual_axis_confusion"] = misconception_dual_axis_confusion(
            scene, series_index=series_index, point_index=point_index, panel_index=panel_index
        )
    if numeric and task.subskill == "exact_value" and scene.chart_type == "stacked" and series_index > 0:
        candidates["stacked_cumulative_confusion"] = misconception_stacked_cumulative(
            scene, series_index=series_index, point_index=point_index, panel_index=panel_index
        )
    if len(scene.panels) > 1 and (numeric or task.answer_type == "choice"):
        other_panel = (panel_index + 1) % len(scene.panels)
        if numeric and task.subskill == "exact_value":
            candidates["wrong_panel"] = answer_reading(
                scene, series_index=series_index, point_index=point_index, panel_index=other_panel
            )
        elif task.subskill == "highest_at_x":
            other_highest = max(
                scene.panels[other_panel].series, key=lambda item: item.values[point_index]
            ).name
            candidates["wrong_panel"] = other_highest

    if len(panel.series) > 1 and (numeric or task.answer_type == "choice"):
        other_index = (series_index + 1) % len(panel.series)
        if numeric and task.subskill == "exact_value":
            candidates["wrong_series"] = answer_reading(
                scene, series_index=other_index, point_index=point_index, panel_index=panel_index
            )
        elif task.answer_type == "choice":
            candidates["wrong_series"] = next(
                series.name
                for series in panel.series
                if series.name != task.reference_answer
            )
    if numeric and task.subskill == "exact_value":
        value = answer_reading(scene, series_index=series_index, point_index=point_index, panel_index=panel_index)
        candidates["off_by_tick"] = round(value + max(1.0, (panel.axes.y_max - panel.axes.y_min) * 0.05), 2)
    if task.subskill == "percent_change":
        first_point = int(params["first_point"])
        last_point = int(params["last_point"])
        axis_min = panel.axes.y_min
        first = answer_reading(scene, series_index=series_index, point_index=first_point, panel_index=panel_index)
        last = answer_reading(scene, series_index=series_index, point_index=last_point, panel_index=panel_index)
        if axis_min > 0 and first != axis_min:
            candidates["truncated_baseline_ignored"] = round((last - axis_min) / (first - axis_min) * 100, 2)
        if len(panel.series) > 1:
            candidates["wrong_series"] = answer_percent_change(
                scene,
                series_index=(series_index + 1) % len(panel.series),
                first_point=first_point,
                last_point=last_point,
                panel_index=panel_index,
            )
    return candidates


def compute_distractors(scene: SceneSpec, task: Task) -> dict[str, Any]:
    """Compute applicable collision-filtered misconception answers for a task."""

    candidates = compute_distractor_candidates(scene, task)
    tolerance = task.tolerance if task.tolerance is not None else 0.01
    return filter_distractors(task.reference_answer, candidates, tolerance)
