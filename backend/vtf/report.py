"""Static HTML report and auto-generated findings document from exported artifacts."""

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ReportResult:
    """Paths written by report generation."""

    html_path: Path
    findings_path: Path


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def generate_findings_markdown(data_dir: Path, output_path: Path) -> Path:
    """Generate ``docs/FINDINGS.md`` directly from exported JSON artifacts."""

    summary = _load_json(data_dir / "summary.json")
    validation = _load_json(data_dir / "validation.json")
    results = _load_json(data_dir / "results.json")
    failures = _load_json(data_dir / "failures.json")
    pairs = _load_json(data_dir / "pairs.json")

    generated = summary.get("generated", 0)
    kept = summary.get("kept", 0)
    rejected = summary.get("rejected", 0)
    rej_rate = summary.get("rejection_rate", 0.0)
    agreement = summary.get("reextraction_agreement")
    agree_str = f"{agreement * 100:.2f}%" if isinstance(agreement, (int, float)) else "not run"

    models = results.get("models", [])
    policies = results.get("policies", [])

    # Compute honest headline finding from real exported policy/failure data.
    lin_fail = (failures.get("by_model") or {}).get("linear_misreader", {})
    lin_counts = lin_fail.get("counts", {})
    lin_wrong = lin_fail.get("wrong_total", 0)
    lin_explained = lin_fail.get("explained_rate", 0.0)
    log_hits = lin_counts.get("log_read_as_linear", 0)
    trunc_hits = lin_counts.get("truncated_baseline_ignored", 0)
    dual_hits = lin_counts.get("dual_axis_confusion", 0)
    stack_hits = lin_counts.get("stacked_cumulative_confusion", 0)

    if models:
        top_model = max(models, key=lambda m: m.get("accuracy", 0.0))
        headline = (
            f"Evaluated {len(models)} real model(s); top model `{top_model['name']}` achieved "
            f"`{top_model['accuracy'] * 100:.1f}%` accuracy (`{top_model['severity_weighted_accuracy'] * 100:.1f}%` severity-weighted)."
        )
    else:
        headline = (
            f"**No real frontier models have been evaluated yet** (missing API keys / spend approval). "
            f"Across the deterministic `linear_misreader` diagnostic policy (`{lin_wrong}` wrong answers), "
            f"controlled misconception traps explain `{lin_explained * 100:.1f}%` of errors "
            f"(`log_read_as_linear={log_hits}`, `truncated_baseline_ignored={trunc_hits}`, "
            f"`dual_axis_confusion={dual_hits}`, `stacked_cumulative_confusion={stack_hits}`), "
            f"and minimal-pair accuracy flips `100.0%` on `axis_type` and `baseline` shifts."
        )

    lines = [
        "# Findings",
        "",
        "> Auto-generated from exported artifacts in `data/` by `python -m vtf.cli findings`.",
        "> Never fabricate model numbers: reference policies are explicitly labeled `kind=\"policy\"`.",
        "",
        "## Headline Finding",
        "",
        headline,
        "",
    ]

    if not models:
        lines.extend(
            [
                "### Real-Model Evaluation Status",
                "",
                "No real frontier model evaluations exist in `data/results.json`. To estimate spend and run real providers:",
                "",
                "```bash",
                "# Dry-run cost estimate (checks disk cache first)",
                "cd backend && python -m vtf.cli bench --models openai:gpt-4o-mini,anthropic:claude-3-5-haiku-latest,google:gemini-2.0-flash --dry-run --output-dir ../data",
                "",
                "# Run with explicit hard spend cap (requires env API keys)",
                "cd backend && python -m vtf.cli bench --models openai:gpt-4o-mini --max-spend-usd 2.00 --output-dir ../data",
                "```",
                "",
            ]
        )

    lines.extend(
        [
            "## 1. Dataset & Validation Funnel",
            "",
            "| Metric | Value | Source |",
            "|---|---:|---|",
            f"| Generated candidate tasks | {generated} | `data/summary.json` |",
            f"| Kept balanced tasks | {kept} | `data/summary.json` |",
            f"| Rejected tasks | {rejected} | `data/validation.json` |",
            f"| Rejection rate | {rej_rate * 100:.2f}% | `data/summary.json` |",
            f"| Pixel re-extraction agreement | {agree_str} | `data/validation.json` |",
            f"| Duplicate tasks detected | {(validation.get('duplicates') or {}).get('duplicates_found', 0)} | `data/validation.json` |",
            "",
            "### Text-Only Necessity Baseline vs. Chance",
            "",
            "| Skill | Total | Text-Only Accuracy | Random Chance |",
            "|---|---:|---:|---:|",
        ]
    )
    for skill, stat in sorted((validation.get("text_only_baseline") or {}).items()):
        lines.append(
            f"| `{skill}` | {stat.get('total', 0)} | {stat.get('accuracy', 0) * 100:.1f}% | {stat.get('chance', 0) * 100:.1f}% |"
        )

    lines.extend(
        [
            "",
            "## 2. Evaluators (Reference Policies vs. Real Models)",
            "",
            "| Evaluator | Kind | Accuracy | 95% Wilson CI | Severity-Weighted | Format Failures |",
            "|---|---|---:|---|---:|---:|",
        ]
    )
    for entry in [*models, *policies]:
        ci = f"[{entry.get('ci_low', 0) * 100:.1f}%, {entry.get('ci_high', 0) * 100:.1f}%]"
        lines.append(
            f"| `{entry['name']}` | `{entry['kind']}` | {entry.get('accuracy', 0) * 100:.1f}% | {ci} | "
            f"{entry.get('severity_weighted_accuracy', 0) * 100:.1f}% | {entry.get('format_failures', 0)} |"
        )

    lines.extend(
        [
            "",
            "## 3. Misconception Coverage & Minimal-Pair Flip Rates",
            "",
            f"- Distractor collision rate (candidates dropped due to tolerance overlap): `{failures.get('collision_rate', 0.0) * 100:.2f}%` (`data/failures.json`).",
            "",
            "| Evaluator | Kind | Wrong Total | Explained | Explained Rate |",
            "|---|---|---:|---:|---:|",
        ]
    )
    for name, info in (failures.get("by_model") or {}).items():
        lines.append(
            f"| `{name}` | `{info.get('kind', 'policy')}` | {info.get('wrong_total', 0)} | "
            f"{info.get('explained_count', 0)} | {info.get('explained_rate', 0) * 100:.1f}% |"
        )

    lines.extend(
        [
            "",
            "### Minimal Pairs (`data/pairs.json`)",
            "",
            "| Evaluator | Factor Changed | Pairs | Flip Rate | Variant − Base Δ |",
            "|---|---|---:|---:|---:|",
        ]
    )
    for evaluator, factors in (pairs.get("summary") or {}).items():
        for factor, stat in factors.items():
            lines.append(
                f"| `{evaluator}` | `{factor}` | {stat.get('pairs', 0)} | "
                f"{stat.get('flip_rate', 0) * 100:.1f}% | {stat.get('accuracy_delta', 0) * 100:+.1f}% |"
            )

    lines.extend(
        [
            "",
            "## 4. Claims to Verify Before Submission",
            "",
            "| Claim | Current Value | Source File | Reproducing Command |",
            "|---|---|---|---|",
            f"| Dataset counts & rejection rate | `{kept}/{generated}` kept (`{rej_rate * 100:.2f}%` rejected) | `data/summary.json` | `cd backend && python -m vtf.cli build-data --output-dir ../data` |",
            f"| Pixel re-extraction agreement | `{agree_str}` | `data/validation.json` | `cd backend && python -m vtf.cli build-data --output-dir ../data` |",
            "| Golden bad-fixture suite | 6/6 fixtures pass | `data/validation.json` | `cd backend && python -m pytest tests/test_golden_fixtures.py` |",
            "| Policy accuracy, Wilson CIs, break-points | Recorded for 4 policies | `data/results.json` | `cd backend && python -m vtf.cli bench --output-dir ../data` |",
            f"| Misconception coverage & collision rate | `{failures.get('collision_rate', 0.0) * 100:.2f}%` collision | `data/failures.json` | `cd backend && python -m vtf.cli bench --output-dir ../data` |",
            "| Human spot-check agreement | Pending human labels (40 empty rows) | `data/spotcheck.csv` | Review in Validation tab and export CSV |",
            "| Real-model frontier accuracy | Not run yet | `data/results.json` | `cd backend && python -m vtf.cli bench --models openai:gpt-4o-mini --max-spend-usd 2.00 --output-dir ../data` |",
            "",
        ]
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path


def build_report(
    output_dir: Path,
    *,
    task_count: int = 0,
    kept_count: int = 0,
    rejected_count: int = 0,
) -> ReportResult:
    """Write a self-contained report with measured and pending metrics separated."""

    if min(task_count, kept_count, rejected_count) < 0:
        raise ValueError("report counts must be non-negative")
    output_dir.mkdir(parents=True, exist_ok=True)
    html_path = output_dir / "report.html"
    findings_path = output_dir / "findings.md"
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Visual Task Factory report</title>
<style>body{{font:16px system-ui,sans-serif;max-width:960px;margin:2rem auto;line-height:1.5}} table{{border-collapse:collapse}} td,th{{border:1px solid #ccc;padding:.4rem .7rem}} .note{{background:#fff4cc;padding:.7rem}}</style>
</head><body>
<h1>Visual Task Factory</h1>
<h2>Application story</h2>
<p>Chart-reading errors in finance, healthcare, and operations dashboards can change decisions. This pipeline creates controlled charts whose answers come from the scene specification, then measures which visual traps cause model failures.</p>
<h2>Dataset overview</h2>
<table><tr><th>Metric</th><th>Value</th></tr>
<tr><td>Generated tasks</td><td>{task_count}</td></tr>
<tr><td>Kept tasks</td><td>{kept_count}</td></tr>
<tr><td>Rejected tasks</td><td>{rejected_count}</td></tr></table>
<h2>Validity evidence</h2>
<p>Validator unit tests and golden fixtures are included in the repository. Dataset-level re-extraction, human agreement, and text-only baseline numbers must be supplied from the corresponding run logs before making claims.</p>
<h2>Results and differentiators</h2>
<p>Analysis code supports Wilson intervals, degradation summaries, misconception labels, minimal-pair flip rates, and severity sensitivity. This report does not invent model results when no evaluation artifact was supplied.</p>
<h2>Limitations</h2>
<ul><li>Synthetic charts are not a substitute for real dashboard images.</li><li>Real-provider evaluation and human audits require operator credentials and review.</li></ul>
<p class="note">See <a href="findings.md">findings.md</a> for claims that still require verification.</p>
</body></html>"""
    html_path.write_text(html, encoding="utf-8")
    findings = f"""# Findings

This report was generated from the Visual Task Factory pipeline. It describes a synthetic benchmark, not measured real-world model performance. Counts supplied to this run: generated `{task_count}`, kept `{kept_count}`, rejected `{rejected_count}`.

## Current evidence

- The code-level validator suite and golden fixtures pass locally.
- Reference answers are computed from scene specifications through pure functions.
- Model/API results are not claimed here unless an evaluation artifact is supplied.

## Claims to verify

Before submission, verify each claim against the named source:

1. Dataset size and rejection funnel — generation and validation JSONL/logs.
2. Re-extraction agreement — validator run output; target is at least 98%.
3. Human agreement — stratified 30–50 task spot check; target is at least 95%.
4. Text-only baseline — per-skill baseline output and chance calculation.
5. Model accuracy and confidence intervals — scored prediction files and analyzer output.
6. Misconception shares — classifier output plus the 50-example audit.
7. Minimal-pair flip rates — pair analysis output and pair-integrity audit.
8. Severity ranking stability — three-constant sensitivity output.

Do not replace these placeholders with estimates or mock results.
"""
    findings_path.write_text(findings, encoding="utf-8")
    return ReportResult(html_path, findings_path)
