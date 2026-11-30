"""Golden bad-fixture suite and text-only necessity baseline."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from vtf.render.boxes import PixelBox
from vtf.schemas import Task
from vtf.validate.pipeline import validate_task


def run_golden_fixtures() -> list[dict[str, Any]]:
    """Run all documented golden bad/good fixtures and return structured evidence."""

    def _task(reference: object = 10, question: str = "What is the value?", tolerance: float = 1.0) -> Task:
        return Task(
            task_id="golden-fixture",
            image_path=Path("image.png"),
            scene_id="scene",
            skill="reading",
            subskill="exact_value",
            question=question,
            answer_type="numeric",
            reference_answer=reference,
            tolerance=tolerance,
        )

    cases = [
        (
            "ambiguous_bars",
            "ambiguous_choice",
            validate_task(_task(), extracted_answer=10, choice_values=(100, 99, 100)),
        ),
        (
            "clipped_label",
            "box_out_of_canvas",
            validate_task(
                _task(),
                extracted_answer=10,
                evidence={"ticks": [PixelBox(95, 0, 110, 10)]},
                canvas=(100, 100),
                required_evidence=("ticks",),
            ),
        ),
        (
            "occluded_series",
            "occluded_element",
            validate_task(
                _task(),
                extracted_answer=10,
                evidence={"target": [PixelBox(10, 10, 20, 20)], "occluder": [PixelBox(10, 10, 20, 20)]},
                canvas=(100, 100),
                required_evidence=("target",),
                occluded_pairs=(("target", "occluder"),),
            ),
        ),
        (
            "wrong_reference",
            "reference_mismatch",
            validate_task(_task(reference=11, tolerance=0.5), extracted_answer=10),
        ),
        (
            "text_answerable",
            "text_answerable",
            validate_task(_task(question="What is the value 10?"), extracted_answer=10),
        ),
        (
            "good_task",
            None,
            validate_task(
                _task(),
                extracted_answer=10,
                evidence={"marks": [PixelBox(10, 10, 20, 20)]},
                canvas=(100, 100),
                required_evidence=("marks",),
            ),
        ),
    ]

    results: list[dict[str, Any]] = []
    for name, expected_reason, outcome in cases:
        expected_pass = expected_reason is None
        results.append(
            {
                "name": name,
                "expected_passed": expected_pass,
                "expected_reason": expected_reason,
                "actual_passed": outcome.passed,
                "actual_reason": outcome.reason,
                "passed": (outcome.passed == expected_pass and outcome.reason == expected_reason),
            }
        )
    return results


def evaluate_text_only_baseline(tasks: list[Task]) -> dict[str, dict[str, float | int]]:
    """Measure a simple text-only majority-guess baseline versus random chance per skill."""

    by_skill: dict[str, list[Task]] = {}
    for task in tasks:
        by_skill.setdefault(task.skill, []).append(task)

    summary: dict[str, dict[str, float | int]] = {}
    for skill, group in sorted(by_skill.items()):
        total = len(group)
        if group[0].answer_type == "numeric":
            # Numeric text-only baseline cannot recover arbitrary values from question text.
            hits = 0
            chance = 0.0
        elif group[0].answer_type == "yes_no":
            counts = Counter(bool(t.reference_answer) for t in group)
            majority = counts.most_common(1)[0][0]
            hits = sum(bool(t.reference_answer) == majority for t in group)
            chance = 0.5
        else:
            # Choice questions: deterministic positional guess ("Series 1") vs 1/n_choices chance.
            guess = "Series 1"
            hits = sum(str(t.reference_answer) == guess for t in group)
            avg_choices = sum(len(t.choices or ["a", "b"]) for t in group) / total
            chance = round(1.0 / avg_choices, 4)
        summary[skill] = {
            "total": total,
            "accuracy": round(hits / total, 4) if total else 0.0,
            "chance": chance,
        }
    return summary
