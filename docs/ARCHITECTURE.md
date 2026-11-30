# Architecture

Visual Task Factory is a deterministic synthetic benchmark pipeline that generates
chart images, questions with misconception-matched distractors, and reference answers
computed entirely from a scene specification — never from a model. A thin FastAPI
server exposes the exported artifacts, and a React frontend visualises them.

## Core Invariant

> No model client, API key, or network call may be imported or referenced in the
> `scene`, `render`, or `questions` modules. Ground truth flows only from the
> scene spec through pure functions.

This boundary is enforced by `backend/tests/test_architecture.py`, which
programmatically scans the import graph of `vtf.scene`, `vtf.render`, and
`vtf.questions` and fails if any of `httpx`, `openai`, `anthropic`,
`google.generativeai`, or `vtf.eval` appears.

## Data Flow

```mermaid
flowchart LR
  Spec["SceneSpec\n(vtf.scene)"] --> Render["Matplotlib Agg Renderer\n(vtf.render)"]
  Render --> QA["6-Skill Templates + Pure Answers\n(vtf.questions)"]
  QA --> Val["Pixel Re-extraction + 6 Validators\n(vtf.validate)"]
  Val --> Export["Exported Artifacts\n(data/)"]
  Export --> Eval["Cached & Budgeted Eval\n(vtf.eval + vtf.analyze)"]
  Eval --> Export
  Export --> API["FastAPI Read-Only Server\n(vtf.api :8001)"]
  API --> Web["React + Vite + Tailwind\n(frontend/ :5173)"]
  Export -. "static JSON fallback" .-> Web
```

## Module Boundaries

| Module | Responsibility | Imports from vtf.* | External deps |
|--------|---------------|-------------------|---------------|
| `vtf.scene` | Generate `SceneSpec` Pydantic models with seeded RNG | `vtf.schemas`, `vtf.config` | `numpy` |
| `vtf.render` | Render spec to PNG via Matplotlib Agg; return pixel boxes | `vtf.schemas` | `matplotlib`, `numpy` |
| `vtf.questions` | 6-skill question templates + pure `answers.py` | `vtf.schemas` | (none) |
| `vtf.validate` | Pixel re-extraction, ambiguity, evidence, necessity, duplicates, golden fixtures, pairs | `vtf.schemas`, `vtf.render`, `vtf.questions` | `numpy`, `PIL` |
| `vtf.eval` | Scoring, severity, model adapters, budget, disk cache | `vtf.schemas` | `httpx` |
| `vtf.analyze` | Misconception classifier, pair analysis, stats, audit export | `vtf.schemas` | (none) |
| `vtf.pipeline` | Orchestrates build_dataset, bench_policies, export_web | all above | (none) |
| `vtf.api` | Thin FastAPI server; reads JSON/JSONL/PNG only | `vtf.schemas`, `vtf.eval.scorer`, `vtf.eval.severity`, `vtf.analyze.classify` | `fastapi`, `uvicorn` |
| `vtf.cli` | Typer CLI entry point | `vtf.pipeline`, `vtf.demo`, `vtf.report` | `typer` |

## API Layer

The API (`backend/vtf/api.py`) is strictly read-only over exported artifacts.
It never calls `scene`, `render`, `questions`, `dataset`, or `pipeline` —
enforced by `test_api.py::test_api_does_not_import_pipeline_generation_modules`.

The only write-like endpoint is `POST /api/score`, which scores a user's answer
against a pre-exported task using `vtf.eval.scorer` and `vtf.analyze.classify`.

## Frontend Architecture

The React SPA (`frontend/`) uses a typed API client (`frontend/src/api/client.ts`)
that fetches from the FastAPI backend at `http://127.0.0.1:8001/api/`.
If the backend is unreachable, the client transparently falls back to static
JSON files in `frontend/public/sample/`, enabling offline hosting and demos.

Design tokens live in `frontend/src/styles/tokens.css` with CSS custom properties,
consumed by `tailwind.config.js` via `var(--vtf-*)`.

## Determinism

Every stochastic operation is seeded from a single `seed` parameter (default 7).
The same seed must produce the same image hash. This is guaranteed by:
- Matplotlib's `Agg` backend (no windowing system dependency)
- `numpy.random.default_rng(seed)` throughout scene generation
- Pinned dependency versions in `backend/requirements.txt`
