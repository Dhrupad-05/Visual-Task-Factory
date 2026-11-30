from pathlib import Path
import json

from typer.testing import CliRunner

from vtf.cli import app
from vtf.demo import run_demo
from vtf.report import build_report, generate_findings_markdown


def test_report_writes_static_html_and_findings(tmp_path: Path) -> None:
    result = build_report(tmp_path, task_count=12, kept_count=10, rejected_count=2)

    assert result.html_path.exists()
    assert result.findings_path.exists()
    html = result.html_path.read_text(encoding="utf-8")
    findings = result.findings_path.read_text(encoding="utf-8")
    assert "Visual Task Factory" in html
    assert "Validity evidence" in html
    assert "Claims to verify" in findings
    assert "synthetic" in findings.lower()


def test_demo_uses_cache_on_rerun(tmp_path: Path) -> None:
    first = run_demo(tmp_path, n=5, model_name="mock")
    second = run_demo(tmp_path, n=5, model_name="mock")

    assert first.task_count == second.task_count == 5
    assert first.api_calls == 5
    assert second.api_calls == 0
    assert second.cache_hits == 5
    assert (tmp_path / "demo.jsonl").exists()


def test_cli_report_and_demo_commands(tmp_path: Path) -> None:
    report = CliRunner().invoke(app, ["report", "--output-dir", str(tmp_path / "report")])
    demo = CliRunner().invoke(app, ["demo", "--n", "2", "--output-dir", str(tmp_path / "demo")])

    assert report.exit_code == 0, report.stdout
    assert demo.exit_code == 0, demo.stdout
    assert (tmp_path / "report" / "report.html").exists()
    assert (tmp_path / "demo" / "demo.jsonl").exists()


def test_generate_findings_markdown_from_artifacts(tmp_path: Path) -> None:
    (tmp_path / "summary.json").write_text(
        json.dumps({"generated": 12, "kept": 10, "rejected": 2, "rejection_rate": 2 / 12, "reextraction_agreement": 1.0}),
        encoding="utf-8",
    )
    (tmp_path / "validation.json").write_text(
        json.dumps({"duplicates": {"duplicates_found": 0}, "text_only_baseline": {"reading": {"total": 2, "accuracy": 0.0, "chance": 0.0}}}),
        encoding="utf-8",
    )
    (tmp_path / "results.json").write_text(
        json.dumps({"models": [], "policies": [{"name": "oracle", "kind": "policy", "accuracy": 1.0, "ci_low": 0.7, "ci_high": 1.0, "severity_weighted_accuracy": 1.0, "format_failures": 0}]}),
        encoding="utf-8",
    )
    (tmp_path / "failures.json").write_text(
        json.dumps({"collision_rate": 0.05, "by_model": {"linear_misreader": {"kind": "policy", "wrong_total": 4, "explained_count": 3, "explained_rate": 0.75, "counts": {"log_read_as_linear": 3}}}}),
        encoding="utf-8",
    )
    (tmp_path / "pairs.json").write_text(json.dumps({"summary": {}}), encoding="utf-8")

    out = generate_findings_markdown(tmp_path, tmp_path / "FINDINGS.md")
    text = out.read_text(encoding="utf-8")
    assert "No real frontier models have been evaluated yet" in text
    assert "10" in text
    assert "Claims to Verify" in text
    assert "log_read_as_linear=3" in text
