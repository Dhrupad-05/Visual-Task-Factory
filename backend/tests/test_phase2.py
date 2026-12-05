import asyncio
import csv
import json
from pathlib import Path

import httpx
import pytest

from vtf.analyze.classify import summarize_failures
from vtf.analyze.severity import sensitivity_report
from vtf.analyze.stats import compute_breakpoint
from vtf.eval.adapters import (
    AnthropicAdapter,
    GoogleAdapter,
    MockModelAdapter,
    OpenAIAdapter,
    TransientProviderError,
    build_real_adapter,
    estimate_run_cost,
    format_prompt,
)
from vtf.eval.cache import DiskCache
from vtf.eval.runner import EvaluationRunner
from vtf.eval.scorer import ScoreResult, score_task
from vtf.pipeline import bench_policies, build_dataset
from vtf.questions.answers import (
    misconception_dual_axis_confusion,
    misconception_stacked_cumulative,
)
from vtf.questions.templates import generate_tasks
from vtf.render.charts import render_scene
from vtf.scene.generator import DIFFICULTY_KNOB_LEVELS, generate_scene
from vtf.schemas import AxisSpec, PanelSpec, SceneSpec, SeriesSpec, Task
from vtf.validate.pixel import extract_answer_from_render


def test_new_chart_families_render_and_reextract(tmp_path: Path) -> None:
    for chart_type in ("bar", "line", "scatter", "dual_axis", "stacked", "multi_panel"):
        scene = generate_scene(
            seed=42,
            chart_type=chart_type,
            n_series=3,
            n_points=4,
            resolution="low",
        )
        res = render_scene(scene, tmp_path / f"{chart_type}.png")
        assert res.boxes["plot_box"]
        assert res.boxes["marks"]
        assert all(
            0 <= box.x0 <= box.x1 <= res.width and 0 <= box.y0 <= box.y1 <= res.height
            for group in res.boxes.values()
            for box in group
        )
        for task in generate_tasks(scene):
            extracted = extract_answer_from_render(task, scene, res)
            if isinstance(task.reference_answer, (int, float)) and not isinstance(
                task.reference_answer, bool
            ):
                assert abs(float(extracted) - float(task.reference_answer)) <= (task.tolerance or 0.5)
            else:
                assert extracted == task.reference_answer


def test_hand_computed_dual_axis_and_stacked_distractors() -> None:
    # Hand computation (dual_axis):
    # Right series value=500 on [0, 1000] is fraction 0.5; mapped onto left [0, 100] -> 50.0.
    dual_scene = SceneSpec(
        id="dual-hand",
        seed=1,
        chart_type="dual_axis",
        panels=[
            PanelSpec(
                axes=AxisSpec(
                    x_type="categorical",
                    y_type="linear",
                    y_min=0,
                    y_max=100,
                    dual_axis=True,
                    right_y_min=0,
                    right_y_max=1000,
                ),
                series=[
                    SeriesSpec(name="Left", color="#111111", values=[20, 40], axis="left"),
                    SeriesSpec(name="Right", color="#222222", values=[500, 750], axis="right"),
                ],
                x_labels=["Q1", "Q2"],
            )
        ],
    )
    assert misconception_dual_axis_confusion(dual_scene, series_index=1, point_index=0) == 50.0

    # Hand computation (stacked):
    # Series 0 = 30, Series 1 = 45 -> cumulative top at Series 1 is 30 + 45 = 75.0.
    stacked_scene = SceneSpec(
        id="stack-hand",
        seed=2,
        chart_type="stacked",
        panels=[
            PanelSpec(
                axes=AxisSpec(x_type="categorical", y_type="linear", y_min=0, y_max=100),
                series=[
                    SeriesSpec(name="S1", color="#111111", values=[30]),
                    SeriesSpec(name="S2", color="#222222", values=[45]),
                ],
                x_labels=["Q1"],
            )
        ],
    )
    assert misconception_stacked_cumulative(stacked_scene, series_index=1, point_index=0) == 75.0


def test_difficulty_knobs_and_breakpoint_metric() -> None:
    tasks = [
        Task(
            task_id=f"t-{lvl}-{i}",
            image_path=Path("x.png"),
            scene_id="s",
            skill="reading",
            subskill="exact_value",
            question="Q?",
            answer_type="numeric",
            reference_answer=10,
            tolerance=0.5,
            difficulty={"noise": lvl, "series_count": 2, "color_similarity": "distinct", "clutter": "none", "resolution": "high"},
        )
        for lvl in DIFFICULTY_KNOB_LEVELS["noise"]
        for i in range(4)
    ]
    # none: 4/4 (100%), light: 3/4 (75%), heavy: 1/4 (25% < 50% -> breakpoint="heavy")
    flags = [True] * 4 + [True, True, True, False] + [True, False, False, False]
    scores = [ScoreResult(ok, False, 10 if ok else 0, "") for ok in flags]
    assert compute_breakpoint(tasks, scores, knob="noise") == "heavy"

    all_pass = [ScoreResult(True, False, 10, "") for _ in tasks]
    assert compute_breakpoint(tasks, all_pass, knob="noise") is None


def test_strict_answer_prefix_and_chain_of_thought_isolation() -> None:
    task = Task(
        task_id="cot-1",
        image_path=Path("x.png"),
        scene_id="s",
        skill="reading",
        subskill="exact_value",
        question="What is the value?",
        answer_type="numeric",
        reference_answer=42.0,
        tolerance=0.5,
    )
    # Earlier number 999 in reasoning must be ignored when Answer: is present.
    res = score_task(task, "First I see 999 on the axis.\nAnswer: 42.0", require_answer_prefix=True)
    assert res.correct is True
    assert res.format_failure is False

    missing_prefix = score_task(task, "The value is 42.0", require_answer_prefix=True)
    assert missing_prefix.correct is False
    assert missing_prefix.format_failure is True


def test_env_gated_adapters_skip_cleanly_and_mock_http_and_cost_estimator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    assert build_real_adapter("openai:gpt-4o-mini") is None
    assert build_real_adapter("anthropic:claude-3-5-haiku-latest") is None
    assert build_real_adapter("google:gemini-2.0-flash") is None
    assert build_real_adapter("groq:qwen/qwen3.8-27b") is None

    img = tmp_path / "c.png"
    img.write_bytes(b"pngdata")

    oai = OpenAIAdapter(
        api_key="test",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"choices": [{"message": {"content": "Answer: 12"}}]})
        ),
    )
    ant = AnthropicAdapter(
        api_key="test",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"content": [{"text": "Answer: 13"}]})
        ),
    )
    gog = GoogleAdapter(
        api_key="test",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200, json={"candidates": [{"content": {"parts": [{"text": "Answer: 14"}]}}]}
            )
        ),
    )
    assert oai.ask(img, "Q?") == "Answer: 12"
    assert ant.ask(img, "Q?") == "Answer: 13"
    assert gog.ask(img, "Q?") == "Answer: 14"

    # Cost estimator subtracts cache hits.
    cache = DiskCache(tmp_path / "cache")
    t1 = Task(
        task_id="t1",
        image_path=img,
        scene_id="s1",
        skill="reading",
        subskill="exact_value",
        question="Q1?",
        answer_type="numeric",
        reference_answer=12,
    )
    t2 = t1.model_copy(update={"task_id": "t2", "question": "Q2?"})
    cache.put("gpt-4o-mini", format_prompt("Q1?"), img, "Answer: 12")
    est = estimate_run_cost([t1, t2], [("gpt-4o-mini", 0.01)], cache)[0]
    assert est.cached_hits == 1
    assert est.uncached_calls == 1
    assert est.estimated_usd == 0.01

    # Backoff retry works on transient failure.
    class FlakyAdapter:
        def __init__(self) -> None:
            self.attempts = 0

        def ask(self, image_path: Path, prompt: str) -> str:
            self.attempts += 1
            if self.attempts == 1:
                raise TransientProviderError("transient 429", provider="test", model="flaky")
            return "Answer: 12"

    flaky = FlakyAdapter()
    runner = EvaluationRunner(
        adapter=flaky,
        model_name="flaky",
        cache=cache,
        retries=1,
        base_backoff_s=0.001,
        require_answer_prefix=True,
    )
    run = asyncio.run(runner.evaluate([t2]))
    assert run.scores[0].correct is True
    assert flaky.attempts == 2


def test_build_dataset_and_bench_policies_gate(tmp_path: Path) -> None:
    res = build_dataset(tmp_path, per_cell=6, seed=7)
    assert res.rejection_rate < 0.25
    assert res.reextraction_agreement >= 0.98
    assert res.kept >= 100

    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    grid = summary["difficulty_grid"]
    assert set(grid.keys()) == {"reading", "comparison", "relational", "multi_step", "trap_detection", "robustness"}
    for skill_cells in grid.values():
        assert all(count >= 6 for count in skill_cells.values())

    pairs_data = json.loads((tmp_path / "pairs.json").read_text(encoding="utf-8"))
    assert len(pairs_data["items"]) >= 8

    validation = json.loads((tmp_path / "validation.json").read_text(encoding="utf-8"))
    assert all(item["passed"] for item in validation["golden_fixtures"])
    assert validation["reextraction"]["agreement"] >= 0.98
    assert "reading" in validation["text_only_baseline"]

    with (tmp_path / "spotcheck.csv").open("r", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 40
    assert all(row["human_agree"] == "" and row["notes"] == "" for row in rows)

    bench = bench_policies(tmp_path, seed=7)
    assert all(p["kind"] == "policy" for p in bench["policies"])
    assert bench["models"] == []
    assert len(bench["severity_sensitivity"]) == 9

    failures = json.loads((tmp_path / "failures.json").read_text(encoding="utf-8"))
    assert "linear_misreader" in failures["coverage"]
    assert failures["coverage"]["linear_misreader"] > 0.0
    assert "collision_rate" in failures


def test_failure_coverage_and_severity_sensitivity_helpers() -> None:
    t = Task(
        task_id="t",
        image_path=Path("x.png"),
        scene_id="s",
        skill="reading",
        subskill="exact_value",
        question="Q?",
        answer_type="numeric",
        reference_answer=10.0,
        tolerance=0.5,
        distractors={"log_read_as_linear": 50.0},
    )
    summary = summarize_failures([t, t], {"m": ("policy", ["Answer: 50.0", "Answer: 99.0"])})
    assert summary["coverage"]["m"] == 0.5
    rep = sensitivity_report({"good": [(t, 10.0)], "bad": [(t, 50.0)]})
    assert all(row["order"][0] == "good" for row in rep)
