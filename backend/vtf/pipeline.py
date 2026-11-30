"""End-to-end deterministic dataset build, policy/model benchmark, and web export."""

from __future__ import annotations

import asyncio
import csv
from dataclasses import dataclass
import json
from pathlib import Path
import random
from typing import Any

from vtf.analyze.audit import export_audit_sample
from vtf.analyze.classify import summarize_failures
from vtf.analyze.pairs import PairOutcome, analyze_pairs
from vtf.analyze.severity import rank_models, sensitivity_report
from vtf.analyze.stats import accuracy_by_knob, compute_breakpoint, wilson_interval
from vtf.eval.adapters import build_real_adapter, estimate_run_cost
from vtf.eval.budget import Budget
from vtf.eval.cache import DiskCache
from vtf.eval.policies import run_policy
from vtf.eval.runner import EvaluationRunner
from vtf.eval.scorer import ScoreResult, score_task
from vtf.eval.severity import decision_weighted_accuracy, severity_score
from vtf.questions.templates import generate_tasks
from vtf.render.boxes import PixelBox
from vtf.render.charts import RenderResult, render_scene
from vtf.scene.generator import CHART_FAMILIES, DIFFICULTY_KNOB_LEVELS, generate_scene
from vtf.scene.pairs import ScenePair, make_pair
from vtf.schemas import SceneSpec, Task
from vtf.validate.duplicates import duplicate_task_ids
from vtf.validate.golden import evaluate_text_only_baseline, run_golden_fixtures
from vtf.validate.pairs import validate_pair
from vtf.validate.pipeline import validate_task
from vtf.validate.pixel import extract_answer_from_render

SKILLS = ("reading", "comparison", "relational", "multi_step", "trap_detection", "robustness")
LEVELS = ("easy", "medium", "hard")

_TIER_PRESETS: dict[str, dict[str, Any]] = {
    "easy": {
        "n_series": 2,
        "color_similarity": "distinct",
        "clutter": "none",
        "resolution": "high",
        "noise": "none",
    },
    "medium": {
        "n_series": 3,
        "color_similarity": "medium",
        "clutter": "low",
        "resolution": "medium",
        "noise": "light",
    },
    "hard": {
        "n_series": 4,
        "color_similarity": "high",
        "clutter": "high",
        "resolution": "low",
        "noise": "heavy",
    },
}


@dataclass(frozen=True)
class BuildDatasetResult:
    """Counts and paths from building a validated dataset."""

    generated: int
    kept: int
    rejected: int
    rejection_rate: float
    reextraction_agreement: float
    output_dir: Path


def _serialize_boxes(boxes: dict[str, list[PixelBox]]) -> dict[str, list[dict[str, float]]]:
    return {
        group: [
            {
                "x0": round(b.x0, 2),
                "y0": round(b.y0, 2),
                "x1": round(b.x1, 2),
                "y1": round(b.y1, 2),
            }
            for b in group_boxes
        ]
        for group, group_boxes in boxes.items()
    }


def _choice_margin_values(scene: SceneSpec, task: Task) -> tuple[float, float, float] | None:
    if task.subskill != "highest_at_x":
        return None
    panel_idx = int(task.difficulty.get("panel_index", 0))
    point_idx = int(task.difficulty.get("point_index", 0))
    panel = scene.panels[panel_idx]
    vals = sorted((s.values[point_idx] for s in panel.series), reverse=True)
    if len(vals) < 2:
        return None
    span = max(1e-6, panel.axes.y_max - panel.axes.y_min)
    return vals[0], vals[1], span


def _validate_rendered_task(
    task: Task, scene: SceneSpec, render_result: RenderResult
) -> tuple[bool, str | None, float | None]:
    extracted = extract_answer_from_render(task, scene, render_result)
    reextract_error: float | None = None
    if isinstance(task.reference_answer, (int, float)) and not isinstance(task.reference_answer, bool):
        if isinstance(extracted, (int, float)) and not isinstance(extracted, bool):
            reextract_error = round(abs(float(extracted) - float(task.reference_answer)), 4)
    outcome = validate_task(
        task,
        extracted_answer=extracted,
        evidence=render_result.boxes,
        canvas=(render_result.width, render_result.height),
        required_evidence=("marks", "ticks", "plot_box"),
        occluded_pairs=(("marks", "legend_box"),),
        choice_values=_choice_margin_values(scene, task),
    )
    return outcome.passed, outcome.reason, reextract_error


def _write_spotcheck_csv(tasks: list[Task], output_path: Path, *, n: int = 40, seed: int = 7) -> None:
    """Export random kept tasks for human review with EMPTY human_agree/notes columns."""

    count = min(n, len(tasks))
    sample = random.Random(seed).sample(tasks, count)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "task_id",
                "scene_id",
                "image_path",
                "skill",
                "difficulty_level",
                "chart_type",
                "question",
                "reference_answer",
                "tolerance",
                "human_agree",
                "notes",
            ],
        )
        writer.writeheader()
        for task in sample:
            writer.writerow(
                {
                    "task_id": task.task_id,
                    "scene_id": task.scene_id,
                    "image_path": str(task.image_path).replace("\\", "/"),
                    "skill": task.skill,
                    "difficulty_level": task.difficulty.get("level", ""),
                    "chart_type": task.difficulty.get("chart_type", ""),
                    "question": task.question,
                    "reference_answer": task.reference_answer,
                    "tolerance": task.tolerance if task.tolerance is not None else "",
                    "human_agree": "",
                    "notes": "",
                }
            )


def _read_tasks_and_records(data_dir: Path) -> tuple[list[Task], list[dict[str, Any]]]:
    records = [
        json.loads(line)
        for line in (data_dir / "dataset.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    tasks: list[Task] = []
    for row in records:
        task_fields = {k: v for k, v in row.items() if k in Task.model_fields}
        task = Task.model_validate(task_fields)
        if not task.image_path.is_file():
            candidate = data_dir / "images" / task.image_path.name
            if candidate.is_file():
                task = task.model_copy(update={"image_path": candidate})
        tasks.append(task)
    return tasks, records


def build_dataset(
    output_dir: Path,
    *,
    per_cell: int = 12,
    seed: int = 7,
) -> BuildDatasetResult:
    """Generate, render, validate, balance, and persist dataset + validation artifacts."""

    output_dir.mkdir(parents=True, exist_ok=True)
    images_dir = output_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    scenes_by_id: dict[str, SceneSpec] = {}
    renders_by_scene: dict[str, RenderResult] = {}
    candidate_records: list[tuple[Task, SceneSpec, RenderResult]] = []

    # Generate balanced base scenes across chart families, axis types, and difficulty tiers + knob sweeps.
    n_scenes_per_tier = max(per_cell + 6, 18)
    scene_counter = 0
    for level in LEVELS:
        preset = dict(_TIER_PRESETS[level])
        for idx in range(n_scenes_per_tier):
            chart_type = CHART_FAMILIES[idx % len(CHART_FAMILIES)]
            axis_cycle = ("linear", "log", "truncated")[(idx // len(CHART_FAMILIES) + scene_counter) % 3]
            if chart_type in {"bar", "multi_panel"} and idx % 2 == 1:
                axis_cycle = "truncated"
            y_type = "log" if (axis_cycle == "log" and chart_type not in {"dual_axis", "stacked"}) else "linear"
            truncated = axis_cycle == "truncated" and chart_type not in {"dual_axis", "stacked"} and y_type == "linear"
            # Sweep individual knobs across scenes so every knob level has coverage.
            knob_override = dict(preset)
            if idx % 5 == 0:
                knob_override["n_series"] = DIFFICULTY_KNOB_LEVELS["series_count"][idx % 3]
            elif idx % 5 == 1:
                knob_override["color_similarity"] = DIFFICULTY_KNOB_LEVELS["color_similarity"][idx % 3]
            elif idx % 5 == 2:
                knob_override["clutter"] = DIFFICULTY_KNOB_LEVELS["clutter"][idx % 3]
            elif idx % 5 == 3:
                knob_override["resolution"] = DIFFICULTY_KNOB_LEVELS["resolution"][idx % 3]
            else:
                knob_override["noise"] = DIFFICULTY_KNOB_LEVELS["noise"][idx % 3]

            scene = generate_scene(
                seed=seed * 100 + scene_counter,
                chart_type=chart_type,
                n_series=int(knob_override["n_series"]),
                n_points=4 + (scene_counter % 2),
                axis_type=y_type,
                truncated=truncated,
                color_similarity=str(knob_override["color_similarity"]),
                clutter=str(knob_override["clutter"]),
                resolution=str(knob_override["resolution"]),
                noise=str(knob_override["noise"]),
                difficulty_level=level,
            )
            image_path = images_dir / f"{scene.id}.png"
            render_res = render_scene(scene, image_path)
            scenes_by_id[scene.id] = scene
            renders_by_scene[scene.id] = render_res
            for task in generate_tasks(scene):
                candidate_records.append((task.model_copy(update={"image_path": image_path}), scene, render_res))
            scene_counter += 1

    # Also generate controlled minimal pairs (2 per factor across 5 factors = 10 pairs).
    pair_factors = ("axis_type", "baseline", "color_similarity", "dual_axis", "font_size")
    pair_specs: list[ScenePair] = []
    for p_idx in range(10):
        factor = pair_factors[p_idx % len(pair_factors)]
        base_chart = "line" if factor in {"axis_type", "dual_axis"} else "bar"
        base_scene = generate_scene(
            seed=seed * 1000 + p_idx,
            chart_type=base_chart,
            n_series=2,
            n_points=4,
            axis_type="linear",
            truncated=False,
        )
        if factor == "axis_type":
            # Ensure positive y_min on base so flipping only y_type to 'log' is valid.
            base_scene.panels[0].axes = base_scene.panels[0].axes.model_copy(update={"y_min": 1.0})
        pair_id = f"pair-{p_idx + 1}"
        pair = make_pair(base_scene, factor=factor, pair_id=pair_id)
        if factor == "baseline":
            vals = [v for s in base_scene.panels[0].series for v in s.values]
            pair.variant.panels[0].axes.y_min = round(max(5.0, min(vals) * 0.7), 1)
        if validate_pair(pair).passed:
            render_pair = ScenePair(
                base=pair.base.model_copy(update={"id": f"{pair_id}-base"}),
                variant=pair.variant.model_copy(update={"id": f"{pair_id}-variant"}),
                pair_id=pair_id,
                variant_of=f"{pair_id}-base",
                factor_changed=factor,
            )
            pair_specs.append(render_pair)
            for member_scene, tag_pair in ((render_pair.base, False), (render_pair.variant, True)):
                img_path = images_dir / f"{member_scene.id}.png"
                r_res = render_scene(member_scene, img_path)
                scenes_by_id[member_scene.id] = member_scene
                renders_by_scene[member_scene.id] = r_res
                for t in generate_tasks(member_scene):
                    updated = t.model_copy(
                        update={
                            "image_path": img_path,
                            "pair_id": pair_id,
                            "variant_of": render_pair.variant_of if tag_pair else None,
                            "factor_changed": factor if tag_pair else None,
                        }
                    )
                    candidate_records.append((updated, member_scene, r_res))

    all_tasks = [item[0] for item in candidate_records]
    dups = duplicate_task_ids(all_tasks)

    valid_records: list[tuple[Task, SceneSpec, RenderResult]] = []
    rejected_records: list[dict[str, Any]] = []
    reason_counts: dict[str, int] = {}
    reextract_total = 0
    reextract_matched = 0
    reextract_errors: list[dict[str, Any]] = []

    for task, scene, render_res in candidate_records:
        if task.task_id in dups:
            reason = "duplicate_task"
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
            rejected_records.append(
                {
                    **task.model_dump(mode="json"),
                    "validation": {**task.validation, "passed": False, "reason": reason},
                }
            )
            continue

        passed, reason, err = _validate_rendered_task(task, scene, render_res)
        reextract_total += 1
        if reason != "reference_mismatch":
            reextract_matched += 1
        if err is not None:
            reextract_errors.append(
                {
                    "task_id": task.task_id,
                    "error": err,
                    "tolerance": task.tolerance or 0.0,
                }
            )
        if passed:
            enriched_task = task.model_copy(
                update={"validation": {**task.validation, "passed": True, "reason": None}}
            )
            valid_records.append((enriched_task, scene, render_res))
        else:
            r_key = reason or "validation_failed"
            reason_counts[r_key] = reason_counts.get(r_key, 0) + 1
            rejected_records.append(
                {
                    **task.model_dump(mode="json"),
                    "validation": {**task.validation, "passed": False, "reason": r_key},
                }
            )

    # Select balanced skill x difficulty grid while always retaining valid pair tasks.
    kept_map: dict[str, tuple[Task, SceneSpec, RenderResult]] = {}
    cell_counts: dict[tuple[str, str], int] = {(s, lvl): 0 for s in SKILLS for lvl in LEVELS}

    for rec in valid_records:
        task = rec[0]
        if task.pair_id is not None:
            kept_map[task.task_id] = rec

    for rec in valid_records:
        task = rec[0]
        if task.task_id in kept_map:
            continue
        lvl = str(task.difficulty.get("level", "medium"))
        key = (task.skill, lvl)
        if cell_counts.get(key, 0) < per_cell:
            kept_map[task.task_id] = rec
            cell_counts[key] = cell_counts.get(key, 0) + 1

    kept_records = list(kept_map.values())
    kept_tasks = [rec[0] for rec in kept_records]

    # Persist dataset.jsonl (with evidence_boxes & scene_spec for Task Explorer).
    with (output_dir / "dataset.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for task, scene, render_res in kept_records:
            row = task.model_dump(mode="json")
            row["evidence_boxes"] = _serialize_boxes(render_res.boxes)
            row["scene_spec"] = scene.model_dump(mode="json")
            handle.write(json.dumps(row, sort_keys=True) + "\n")

    with (output_dir / "rejected.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for row in rejected_records:
            handle.write(json.dumps(row, sort_keys=True) + "\n")

    # Persist scenes_index / pairs.json initial structure.
    tasks_by_id = {t.task_id: t for t in kept_tasks}
    pair_items: list[dict[str, Any]] = []
    for pair in pair_specs:
        target_skill = "multi_step" if pair.factor_changed == "baseline" else "reading"
        base_t = tasks_by_id.get(f"{pair.base.id}-{target_skill}") or tasks_by_id.get(f"{pair.base.id}-reading")
        var_t = tasks_by_id.get(f"{pair.variant.id}-{target_skill}") or tasks_by_id.get(f"{pair.variant.id}-reading")
        if base_t and var_t:
            pair_items.append(
                {
                    "pair_id": pair.pair_id,
                    "factor_changed": pair.factor_changed,
                    "base_task": {
                        **base_t.model_dump(mode="json"),
                        "image_url": f"/api/images/{base_t.image_path.name}",
                    },
                    "variant_task": {
                        **var_t.model_dump(mode="json"),
                        "image_url": f"/api/images/{var_t.image_path.name}",
                    },
                    "outcomes": {},
                }
            )
    (output_dir / "pairs.json").write_text(
        json.dumps({"summary": {}, "items": pair_items}, indent=2), encoding="utf-8"
    )

    generated_count = len(candidate_records)
    kept_count = len(kept_tasks)
    rejected_count = len(rejected_records)
    rejection_rate = round(rejected_count / generated_count, 4) if generated_count else 0.0
    agreement = round(reextract_matched / reextract_total, 4) if reextract_total else 1.0

    skill_counts = {s: sum(1 for t in kept_tasks if t.skill == s) for s in SKILLS}
    difficulty_grid = {
        s: {lvl: sum(1 for t in kept_tasks if t.skill == s and t.difficulty.get("level") == lvl) for lvl in LEVELS}
        for s in SKILLS
    }
    chart_counts: dict[str, int] = {}
    axis_counts: dict[str, int] = {}
    for t in kept_tasks:
        ct = str(t.difficulty.get("chart_type", "bar"))
        at = str(t.difficulty.get("axis_type", "linear"))
        chart_counts[ct] = chart_counts.get(ct, 0) + 1
        axis_counts[at] = axis_counts.get(at, 0) + 1

    summary_payload = {
        "generated": generated_count,
        "kept": kept_count,
        "rejected": rejected_count,
        "rejection_rate": rejection_rate,
        "reextraction_agreement": agreement,
        "models_run": 0,
        "policies_run": 0,
        "skill_counts": skill_counts,
        "difficulty_grid": difficulty_grid,
        "chart_counts": chart_counts,
        "axis_counts": axis_counts,
    }
    (output_dir / "summary.json").write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")

    validation_payload = {
        "funnel": {
            "generated": generated_count,
            "kept": kept_count,
            "rejected": rejected_count,
            "reasons": reason_counts,
        },
        "reextraction": {
            "agreement": agreement,
            "checked": reextract_total,
            "errors": reextract_errors[:120],
        },
        "text_only_baseline": evaluate_text_only_baseline(kept_tasks),
        "golden_fixtures": run_golden_fixtures(),
        "duplicates": {"checked": len(all_tasks), "duplicates_found": len(dups)},
    }
    (output_dir / "validation.json").write_text(json.dumps(validation_payload, indent=2), encoding="utf-8")
    _write_spotcheck_csv(kept_tasks, output_dir / "spotcheck.csv", n=40, seed=seed)

    return BuildDatasetResult(
        generated=generated_count,
        kept=kept_count,
        rejected=rejected_count,
        rejection_rate=rejection_rate,
        reextraction_agreement=agreement,
        output_dir=output_dir,
    )


def _evaluate_entry(
    name: str,
    kind: str,
    tasks: list[Task],
    raw_texts: list[str],
    *,
    require_answer_prefix: bool = False,
) -> dict[str, Any]:
    scores: list[ScoreResult] = [
        score_task(t, raw, require_answer_prefix=require_answer_prefix)
        for t, raw in zip(tasks, raw_texts)
    ]
    total = len(scores)
    correct = sum(s.correct for s in scores)
    ci_low, ci_high = wilson_interval(correct, total)
    sevs = [severity_score(t, s.parsed) for t, s in zip(tasks, scores)]
    by_skill: dict[str, Any] = {}
    for skill in SKILLS:
        s_scores = [s for t, s in zip(tasks, scores) if t.skill == skill]
        if s_scores:
            s_correct = sum(item.correct for item in s_scores)
            s_low, s_high = wilson_interval(s_correct, len(s_scores))
            by_skill[skill] = {
                "correct": s_correct,
                "total": len(s_scores),
                "accuracy": round(s_correct / len(s_scores), 4),
                "ci_low": round(s_low, 4),
                "ci_high": round(s_high, 4),
            }
    breakpoints = {
        knob: compute_breakpoint(tasks, scores, knob=knob)
        for knob in DIFFICULTY_KNOB_LEVELS
    }
    curves = {
        knob: {
            level: {
                "accuracy": round(stat.accuracy, 4),
                "ci_low": round(stat.ci_low, 4),
                "ci_high": round(stat.ci_high, 4),
                "total": stat.total,
            }
            for level, stat in accuracy_by_knob(tasks, scores, knob=knob).items()
        }
        for knob in DIFFICULTY_KNOB_LEVELS
    }
    return {
        "entry": {
            "name": name,
            "kind": kind,
            "accuracy": round(correct / total, 4),
            "ci_low": round(ci_low, 4),
            "ci_high": round(ci_high, 4),
            "severity_weighted_accuracy": round(decision_weighted_accuracy(sevs), 4),
            "format_failures": sum(s.format_failure for s in scores),
            "total": total,
            "correct": correct,
            "by_skill": by_skill,
            "breakpoints": breakpoints,
        },
        "scores": scores,
        "curves": curves,
        "breakpoints": breakpoints,
    }


def bench_policies(
    output_dir: Path,
    *,
    models: list[str] | None = None,
    max_spend_usd: float = 0.0,
    dry_run: bool = False,
    seed: int = 7,
) -> dict[str, Any]:
    """Run reference policies (kind='policy') and optional env-gated real models."""

    tasks, records = _read_tasks_and_records(output_dir)
    if not tasks:
        raise ValueError(f"no tasks found in {output_dir / 'dataset.jsonl'}")

    scenes_by_id: dict[str, SceneSpec] = {}
    for row in records:
        if "scene_spec" in row:
            scene = SceneSpec.model_validate(row["scene_spec"])
            scenes_by_id[scene.id] = scene

    cache = DiskCache(output_dir / "cache")

    # Handle dry-run cost estimate for requested real models.
    active_models: list[tuple[Any, str, float]] = []
    skipped_models: list[str] = []
    for spec in models or []:
        built = build_real_adapter(spec)
        if built is None:
            skipped_models.append(spec)
        else:
            active_models.append(built)

    if dry_run:
        estimates = estimate_run_cost(
            tasks,
            [(name, cost) for _, name, cost in active_models],
            cache,
        )
        return {
            "dry_run": True,
            "estimates": [est.__dict__ for est in estimates],
            "skipped_missing_keys": skipped_models,
        }

    # Re-render scenes in memory only if scenes_by_id exists so pixel_reader inspects real PNGs.
    renders_by_scene: dict[str, RenderResult] = {}
    for scene_id, scene in scenes_by_id.items():
        img_path = output_dir / "images" / f"{scene_id}.png"
        if img_path.is_file():
            renders_by_scene[scene_id] = render_scene(scene, img_path)

    predictions_by_model: dict[str, tuple[str, list[str]]] = {}
    for policy_name in ("oracle", "pixel_reader", "linear_misreader", "chance"):
        predictions_by_model[policy_name] = (
            "policy",
            run_policy(
                policy_name,
                tasks,
                scenes_by_id=scenes_by_id,
                renders_by_scene=renders_by_scene,
                seed=seed,
            ),
        )

    budget = Budget(max_calls=max(len(tasks) * max(1, len(active_models)), 1), max_spend_usd=max_spend_usd)
    for adapter, model_name, cost_per_call in active_models:
        runner = EvaluationRunner(
            adapter=adapter,
            model_name=model_name,
            cache=cache,
            budget=budget,
            max_concurrency=4,
            retries=2,
            cost_per_call_usd=cost_per_call,
            require_answer_prefix=True,
        )
        run_res = asyncio.run(runner.evaluate(tasks))
        predictions_by_model[model_name] = ("model", [s.raw_text for s in run_res.scores])

    policies_entries: list[dict[str, Any]] = []
    models_entries: list[dict[str, Any]] = []
    curves_all: dict[str, Any] = {}
    breakpoints_all: dict[str, Any] = {}
    scores_by_name: dict[str, list[ScoreResult]] = {}
    cases_by_model: dict[str, list[tuple[Task, object]]] = {}

    for name, (kind, raw_texts) in predictions_by_model.items():
        res = _evaluate_entry(
            name,
            kind,
            tasks,
            raw_texts,
            require_answer_prefix=(kind == "model"),
        )
        if kind == "policy":
            policies_entries.append(res["entry"])
        else:
            models_entries.append(res["entry"])
        curves_all[name] = res["curves"]
        breakpoints_all[name] = res["breakpoints"]
        scores_by_name[name] = res["scores"]
        cases_by_model[name] = [(t, s.parsed) for t, s in zip(tasks, res["scores"])]

    all_entries = policies_entries + models_entries
    matrix = []
    for entry in all_entries:
        row: dict[str, Any] = {"name": entry["name"], "kind": entry["kind"]}
        for skill in SKILLS:
            row[skill] = entry["by_skill"].get(skill, {})
        matrix.append(row)

    results_payload = {
        "policies": policies_entries,
        "models": models_entries,
        "skipped_models": skipped_models,
        "skill_model_matrix": matrix,
        "degradation_curves": curves_all,
        "breakpoints": breakpoints_all,
        "severity_sensitivity": sensitivity_report(cases_by_model),
        "note": (
            "Real frontier models evaluated: " + ", ".join(m["name"] for m in models_entries)
            if models_entries
            else "No real model API keys configured; showing deterministic reference policies (kind='policy') only."
        ),
    }
    (output_dir / "results.json").write_text(json.dumps(results_payload, indent=2), encoding="utf-8")

    failures_payload = summarize_failures(tasks, predictions_by_model)
    (output_dir / "failures.json").write_text(json.dumps(failures_payload, indent=2), encoding="utf-8")

    # Update pairs.json with outcomes & flip rate summary.
    pairs_path = output_dir / "pairs.json"
    if pairs_path.exists():
        pairs_data = json.loads(pairs_path.read_text(encoding="utf-8"))
        task_index = {t.task_id: idx for idx, t in enumerate(tasks)}
        pair_summary: dict[str, Any] = {}
        for name, scores in scores_by_name.items():
            outcomes: list[PairOutcome] = []
            for item in pairs_data.get("items", []):
                b_idx = task_index.get(item["base_task"]["task_id"])
                v_idx = task_index.get(item["variant_task"]["task_id"])
                if b_idx is None or v_idx is None:
                    continue
                b_score = scores[b_idx]
                v_score = scores[v_idx]
                item.setdefault("outcomes", {})[name] = {
                    "base_correct": b_score.correct,
                    "variant_correct": v_score.correct,
                    "base_answer": b_score.parsed,
                    "variant_answer": v_score.parsed,
                }
                outcomes.append(
                    PairOutcome(
                        pair_id=item["pair_id"],
                        factor=item["factor_changed"],
                        base_correct=b_score.correct,
                        variant_correct=v_score.correct,
                    )
                )
            if outcomes:
                pair_summary[name] = {
                    factor: {
                        "pairs": s.pairs,
                        "flip_rate": round(s.flip_rate, 4),
                        "accuracy_delta": round(s.accuracy_delta, 4),
                    }
                    for factor, s in analyze_pairs(outcomes).items()
                }
        pairs_data["summary"] = pair_summary
        pairs_path.write_text(json.dumps(pairs_data, indent=2), encoding="utf-8")

    # Update summary.json counts.
    summary_path = output_dir / "summary.json"
    if summary_path.exists():
        summary_data = json.loads(summary_path.read_text(encoding="utf-8"))
        summary_data["policies_run"] = len(policies_entries)
        summary_data["models_run"] = len(models_entries)
        summary_path.write_text(json.dumps(summary_data, indent=2), encoding="utf-8")

    # Export deterministic audit sample from failures.
    if failures_payload["examples"]:
        export_audit_sample(
            failures_payload["examples"],
            output_dir / "audit_sample.jsonl",
            n=min(50, len(failures_payload["examples"])),
            seed=seed,
        )

    return results_payload


def export_web(data_dir: Path, frontend_public_dir: Path) -> None:
    """Export static JSON + referenced PNGs for zero-backend frontend fallback."""

    import shutil

    frontend_public_dir.mkdir(parents=True, exist_ok=True)
    images_out = frontend_public_dir / "images"
    images_out.mkdir(parents=True, exist_ok=True)

    for fname in ("summary.json", "results.json", "pairs.json", "failures.json", "validation.json", "spotcheck.csv"):
        src = data_dir / fname
        if src.exists():
            shutil.copy2(src, frontend_public_dir / fname)

    tasks_out: list[dict[str, Any]] = []
    seen_images: set[str] = set()
    for fname, status_label in (("dataset.jsonl", "kept"), ("rejected.jsonl", "rejected")):
        p = data_dir / fname
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            img_name = Path(str(row.get("image_path", ""))).name
            row["image_url"] = f"/api/images/{img_name}"
            row["chart_type"] = (row.get("difficulty") or {}).get("chart_type", "bar")
            row["axis_type"] = (row.get("difficulty") or {}).get("axis_type", "linear")
            row["difficulty_level"] = (row.get("difficulty") or {}).get("level", "medium")
            row["status"] = status_label
            tasks_out.append(row)
            if img_name and img_name not in seen_images:
                img_src = data_dir / "images" / img_name
                if img_src.is_file():
                    shutil.copy2(img_src, images_out / img_name)
                    seen_images.add(img_name)

    (frontend_public_dir / "tasks.json").write_text(json.dumps(tasks_out), encoding="utf-8")
