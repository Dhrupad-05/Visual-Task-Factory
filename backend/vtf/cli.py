"""Typer command-line entry point."""

from pathlib import Path
import typer

from vtf import __version__
from vtf.demo import run_demo
from vtf.pipeline import bench_policies, build_dataset, export_web
from vtf.report import build_report, generate_findings_markdown

app = typer.Typer(help="Visual Task Factory CLI")


@app.callback(invoke_without_command=True)
def main(
    version: bool = typer.Option(False, "--version", help="Show the version and exit."),
) -> None:
    """Run Visual Task Factory commands."""

    if version:
        typer.echo(__version__)
        raise typer.Exit()


@app.command()
def generate(
    n: int = typer.Option(10, min=1),
    seed: int = 7,
    output_dir: Path = typer.Option(Path("data"), exists=False),
) -> None:
    """Generate a validated dataset batch."""

    per_cell = max(1, n // 18)
    result = build_dataset(output_dir, per_cell=per_cell, seed=seed)
    typer.echo(
        f"generated={result.generated} kept={result.kept} rejected={result.rejected} "
        f"rejection_rate={result.rejection_rate:.2%} (n={n}, seed={seed})"
    )


@app.command("build-data")
def build_data(
    per_cell: int = typer.Option(12, min=1),
    seed: int = typer.Option(7),
    output_dir: Path = typer.Option(Path("../data"), exists=False),
    export_frontend: Path | None = typer.Option(Path("../frontend/public/sample"), exists=False),
) -> None:
    """Build full balanced dataset, validation.json, pairs.json, and spotcheck.csv."""

    res = build_dataset(output_dir, per_cell=per_cell, seed=seed)
    typer.echo(
        f"generated={res.generated} kept={res.kept} rejected={res.rejected} "
        f"rejection_rate={res.rejection_rate:.2%} agreement={res.reextraction_agreement:.2%}"
    )
    if export_frontend is not None:
        export_web(output_dir, export_frontend)


@app.command()
def bench(
    output_dir: Path = typer.Option(Path("../data"), exists=False),
    models: str = typer.Option("", help="Comma-separated real models (e.g. openai:gpt-4o-mini,google:gemini-2.0-flash)."),
    max_spend_usd: float = typer.Option(0.0, min=0.0),
    dry_run: bool = typer.Option(False, "--dry-run"),
    seed: int = typer.Option(7),
    export_frontend: Path | None = typer.Option(Path("../frontend/public/sample"), exists=False),
) -> None:
    """Evaluate reference policies and optional env-gated real models."""

    model_list = [m.strip() for m in models.split(",") if m.strip()]
    res = bench_policies(
        output_dir,
        models=model_list,
        max_spend_usd=max_spend_usd,
        dry_run=dry_run,
        seed=seed,
    )
    if dry_run:
        typer.echo(f"dry_run estimates={res['estimates']} skipped={res['skipped_missing_keys']}")
        return
    typer.echo(
        f"policies={len(res['policies'])} models={len(res['models'])} skipped={len(res['skipped_models'])}"
    )
    if export_frontend is not None:
        export_web(output_dir, export_frontend)


@app.command()
def report(output_dir: Path = typer.Option(Path("report"), exists=False)) -> None:
    """Write the static HTML report and findings document."""

    result = build_report(output_dir)
    typer.echo(f"report: {result.html_path}")
    typer.echo(f"findings: {result.findings_path}")


@app.command()
def findings(
    data_dir: Path = typer.Option(Path("../data"), exists=False),
    output: Path = typer.Option(Path("../docs/FINDINGS.md"), exists=False),
) -> None:
    """Generate docs/FINDINGS.md directly from exported JSON artifacts."""

    written = generate_findings_markdown(data_dir, output)
    typer.echo(f"findings: {written}")


@app.command()
def demo(
    n: int = typer.Option(5, min=1),
    model: str = typer.Option("mock"),
    output_dir: Path = typer.Option(Path("demo"), exists=False),
) -> None:
    """Run the cached local demo without real API calls."""

    result = run_demo(output_dir, n=n, model_name=model)
    typer.echo(f"tasks={result.task_count} api_calls={result.api_calls} cache_hits={result.cache_hits}")
    typer.echo(f"output: {result.output_path}")


if __name__ == "__main__":
    app()
