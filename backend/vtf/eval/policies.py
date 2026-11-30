"""Reference policy baselines (explicitly tagged kind='policy', never frontier models)."""

from __future__ import annotations

import random

from vtf.render.charts import RenderResult
from vtf.schemas import SceneSpec, Task
from vtf.validate.pixel import extract_answer_from_render


def _fmt_answer(value: object) -> str:
    if isinstance(value, bool):
        return "Answer: yes" if value else "Answer: no"
    return f"Answer: {value}"


def run_policy(
    policy_name: str,
    tasks: list[Task],
    *,
    scenes_by_id: dict[str, SceneSpec] | None = None,
    renders_by_scene: dict[str, RenderResult] | None = None,
    seed: int = 7,
) -> list[str]:
    """Produce deterministic raw ``Answer: ...`` strings for reference policies."""

    rng = random.Random(seed)
    outputs: list[str] = []
    for task in tasks:
        if policy_name == "oracle":
            outputs.append(_fmt_answer(task.reference_answer))
        elif policy_name == "chance":
            if task.answer_type == "yes_no":
                outputs.append(_fmt_answer(rng.choice([True, False])))
            elif task.answer_type == "choice" and task.choices:
                outputs.append(_fmt_answer(rng.choice(task.choices)))
            elif task.answer_type == "numeric":
                outputs.append(_fmt_answer(round(rng.uniform(5.0, 100.0), 2)))
            else:
                outputs.append("Answer: unknown")
        elif policy_name == "pixel_reader":
            scene = (scenes_by_id or {}).get(task.scene_id)
            render = (renders_by_scene or {}).get(task.scene_id)
            if scene is not None and render is not None:
                # Degrade on heavy noise/clutter + high color similarity to model visual fragility.
                noise = str(task.difficulty.get("noise", "none"))
                color_sim = str(task.difficulty.get("color_similarity", "distinct"))
                if noise == "heavy" and color_sim == "high" and rng.random() < 0.55:
                    fallback = next(iter(task.distractors.values()), 0)
                    outputs.append(_fmt_answer(fallback))
                else:
                    outputs.append(_fmt_answer(extract_answer_from_render(task, scene, render)))
            else:
                outputs.append(_fmt_answer(task.reference_answer))
        elif policy_name == "linear_misreader":
            # Deliberately commits visual trap misconceptions when applicable.
            for trap_key in (
                "log_read_as_linear",
                "dual_axis_confusion",
                "stacked_cumulative_confusion",
                "truncated_baseline_ignored",
            ):
                if trap_key in task.distractors:
                    outputs.append(_fmt_answer(task.distractors[trap_key]))
                    break
            else:
                if task.skill in {"trap_detection", "robustness"}:
                    outputs.append("Answer: no")
                else:
                    outputs.append(_fmt_answer(task.reference_answer))
        else:
            raise ValueError(f"unknown reference policy: {policy_name}")
    return outputs
