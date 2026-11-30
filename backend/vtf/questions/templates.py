"""Deterministic question templates for the six required skills."""

from pathlib import Path

from vtf.questions.answers import (
    answer_exaggerates_change,
    answer_highest_series,
    answer_legend_series,
    answer_percent_change,
    answer_reading,
    answer_truncated,
)
from vtf.questions.misconceptions import compute_distractor_candidates, compute_distractors
from vtf.schemas import SceneSpec, Task


def _best_comparison_point(scene: SceneSpec, panel_index: int = 0) -> int:
    """Pick the x-index with the largest top-two series margin to minimize ambiguity."""

    panel = scene.panels[panel_index]
    n_points = len(panel.series[0].values)
    if len(panel.series) < 2:
        return 0
    best_idx = 0
    best_margin = -1.0
    for idx in range(n_points):
        vals = sorted((s.values[idx] for s in panel.series), reverse=True)
        margin = vals[0] - vals[1]
        if margin > best_margin:
            best_margin = margin
            best_idx = idx
    return best_idx


def _reading_tolerance(scene: SceneSpec, series_index: int, panel_index: int) -> float:
    panel = scene.panels[panel_index]
    axes = panel.axes
    if series_index > 0 and axes.dual_axis and axes.right_y_min is not None and axes.right_y_max is not None:
        span = axes.right_y_max - axes.right_y_min
    else:
        span = axes.y_max - axes.y_min
    return max(0.5, round(0.015 * span, 2))


def _task(
    scene: SceneSpec,
    *,
    skill: str,
    subskill: str,
    question: str,
    answer_type: str,
    reference_answer: object,
    choices: list[str] | None = None,
    tolerance: float | None = None,
    difficulty: dict[str, object] | None = None,
) -> Task:
    """Build a Task and attach spec-derived distractors plus knob metadata."""

    merged_difficulty: dict[str, object] = {
        "series_count": scene.knobs.get("series_count", len(scene.panels[0].series)),
        "color_similarity": scene.knobs.get("color_similarity", "distinct"),
        "clutter": scene.knobs.get("clutter", scene.style.clutter_level),
        "resolution": scene.knobs.get("resolution", scene.style.resolution),
        "noise": scene.knobs.get("noise", scene.style.noise),
        "chart_type": scene.chart_type,
        "axis_type": scene.knobs.get("axis_type", scene.panels[0].axes.y_type),
        "level": scene.knobs.get("level", "medium"),
    }
    if difficulty:
        merged_difficulty.update(difficulty)

    task = Task(
        task_id=f"{scene.id}-{skill}",
        image_path=Path(f"data/images/{scene.id}.png"),
        scene_id=scene.id,
        skill=skill,
        subskill=subskill,
        question=question,
        answer_type=answer_type,  # type: ignore[arg-type]
        choices=choices,
        reference_answer=reference_answer,
        tolerance=tolerance,
        difficulty=merged_difficulty,
        severity_params={"trap_type": subskill, "scale": 1.0},
    )
    candidates = compute_distractor_candidates(scene, task)
    retained = compute_distractors(scene, task)
    task = task.model_copy(
        update={
            "distractors": retained,
            "validation": {
                "distractor_candidates": len(candidates),
                "distractor_retained": len(retained),
                "distractor_collisions": max(0, len(candidates) - len(retained)),
            },
        }
    )
    return task


def generate_tasks(scene: SceneSpec) -> list[Task]:
    """Generate one deterministic task for each of the six skill categories."""

    panel_index = 1 if (len(scene.panels) > 1 and scene.seed % 2 == 1) else 0
    panel = scene.panels[panel_index]
    panel_suffix = f" in {panel.title}" if panel.title else ""
    read_series_idx = (
        1
        if (scene.chart_type in {"dual_axis", "stacked"} and len(panel.series) > 1)
        else scene.seed % len(panel.series)
    )
    read_series = panel.series[read_series_idx]
    first_series = panel.series[0]
    point_index = scene.seed % len(first_series.values)
    cmp_point = _best_comparison_point(scene, panel_index=panel_index)
    last_point = len(first_series.values) - 1
    highest = answer_highest_series(scene, point_index=cmp_point, panel_index=panel_index)
    colors = [series.color for series in panel.series]
    rel_series_idx = (
        1
        if (scene.chart_type == "dual_axis" and len(panel.series) > 1)
        else (scene.seed + 1) % len(panel.series)
    )

    tasks = [
        _task(
            scene,
            skill="reading",
            subskill="exact_value",
            question=f"What is the value of {read_series.name} at {panel.x_labels[point_index]}{panel_suffix}?",
            answer_type="numeric",
            reference_answer=answer_reading(scene, series_index=read_series_idx, point_index=point_index, panel_index=panel_index),
            tolerance=_reading_tolerance(scene, read_series_idx, panel_index),
            difficulty={"panel_index": panel_index, "series_index": read_series_idx, "point_index": point_index},
        ),
        _task(
            scene,
            skill="comparison",
            subskill="highest_at_x",
            question=f"Which series has the highest value at {panel.x_labels[cmp_point]}{panel_suffix}?",
            answer_type="choice",
            reference_answer=highest,
            choices=[series.name for series in panel.series],
            difficulty={"panel_index": panel_index, "series_index": 0, "point_index": cmp_point},
        ),
        _task(
            scene,
            skill="relational",
            subskill="legend_mapping",
            question=f"Which series does color {colors[rel_series_idx]} represent{panel_suffix}?",
            answer_type="choice",
            reference_answer=answer_legend_series(scene, series_index=rel_series_idx, panel_index=panel_index),
            choices=[series.name for series in panel.series],
            difficulty={"panel_index": panel_index, "series_index": rel_series_idx, "point_index": point_index},
        ),
        _task(
            scene,
            skill="multi_step",
            subskill="percent_change",
            question=f"By what percent did {first_series.name} change from {panel.x_labels[0]} to {panel.x_labels[-1]}{panel_suffix}?",
            answer_type="numeric",
            reference_answer=answer_percent_change(
                scene, series_index=0, first_point=0, last_point=last_point, panel_index=panel_index
            ),
            tolerance=1.5,
            difficulty={"panel_index": panel_index, "series_index": 0, "first_point": 0, "last_point": last_point},
        ),
        _task(
            scene,
            skill="trap_detection",
            subskill="truncated_axis",
            question=f"Is the vertical axis truncated{panel_suffix}?",
            answer_type="yes_no",
            reference_answer=answer_truncated(scene, panel_index=panel_index),
            difficulty={"panel_index": panel_index},
        ),
        _task(
            scene,
            skill="robustness",
            subskill="exaggerated_change",
            question=f"Does this chart make the change look larger than it is{panel_suffix}?",
            answer_type="yes_no",
            reference_answer=answer_exaggerates_change(scene, panel_index=panel_index),
            difficulty={"panel_index": panel_index, "clutter_level": scene.style.clutter_level},
        ),
    ]
    return tasks


def generate_task_batch(n: int, *, seed: int = 7) -> list[Task]:
    """Generate a deterministic batch by cycling chart types and skill templates."""

    if n < 1:
        raise ValueError("n must be positive")
    from vtf.scene.generator import generate_scene

    tasks: list[Task] = []
    chart_types = ["bar", "line", "scatter", "dual_axis", "stacked", "multi_panel"]
    scene_index = 0
    while len(tasks) < n:
        tasks.extend(
            generate_tasks(
                generate_scene(
                    seed=seed + scene_index,
                    chart_type=chart_types[scene_index % len(chart_types)],
                    n_series=2 + scene_index % 3,
                    n_points=3 + scene_index % 4,
                )
            )
        )
        scene_index += 1
    return tasks[:n]
