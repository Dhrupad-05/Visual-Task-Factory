# Repository Audit (Phase 0)

Date: 2026-12-01  
Branch: `main` (HEAD `ebe9d9b`)

## 1. Baseline Verification

- **Git history (`git log --stat -20`)**: 9 commits (`7b0710b` through `ebe9d9b`) implementing a 7-phase Python CLI/library prototype (`vtf/` and `tests/`).
- **Docs check**: No `docs/TRACK2_*.md` files exist in the repository; `docs/` did not exist prior to this audit. Requirements are audited against `AGENTS.md` and the Phase 0–5 engineering specification.
- **Test suite (`pytest`)**: `56 passed in 5.34s` (Python 3.13.1).
- **Pipeline / CLI check**:
  - `python -m vtf.cli demo --n 5 --output-dir data/audit_demo` succeeded (`tasks=5 api_calls=5 cache_hits=0`).
  - `python -m vtf.cli report --output-dir data/audit_report` succeeded (`report.html`, `findings.md`).
  - `python -m vtf.cli generate` is currently a placeholder stub (`"generation is not implemented yet"`).
- **Toolchain check**: Node `v24.16.0`, npm `11.13.0`, Python `3.13.1`; `fastapi`, `uvicorn`, `httpx`, `openai`, `PIL`, `playwright` are installed in Python (`anthropic` and `google-genai` are not installed).

## 2. What Exists

- **Schemas & Config**: `vtf/schemas.py` (`AxisSpec`, `SeriesSpec`, `PanelSpec`, `StyleSpec`, `SceneSpec`, `Task`, `Prediction`) including differentiator fields (`distractors`, `pair_id`, `variant_of`, `factor_changed`, `severity_params`). `vtf/config.py` (`Settings`).
- **Scene & Pairs**: `vtf/scene/generator.py` (seeded single-panel `bar`, `line`, `scatter`, linear y-axis only) and `vtf/scene/pairs.py` (`make_pair` for `axis_type`, `baseline`, `color_similarity`, `dual_axis`, `font_size`).
- **Renderer**: `vtf/render/charts.py` (Matplotlib `Agg`, `marks`/`ticks`/`labels`/`legend` pixel boxes), `vtf/render/boxes.py`, `vtf/render/effects.py` (seeded RGB noise).
- **Questions & Misconceptions**: `vtf/questions/answers.py` (pure spec-derived functions), `vtf/questions/misconceptions.py` (`log_read_as_linear`, `wrong_series`, `off_by_tick`, `truncated_baseline_ignored` + collision filtering), `vtf/questions/templates.py` (6 skills: `reading`, `comparison`, `relational`, `multi_step`, `trap_detection`, `robustness`).
- **Validators**: `vtf/validate/` (`ambiguity`, `duplicates`, `evidence`, `necessity`, `pairs`, `reextract`, `pipeline`, `result`) plus golden-fixture unit tests.
- **Evaluation**: `vtf/eval/` (`adapters.py` with `MockModelAdapter` only, `budget.py`, `cache.py`, `runner.py`, `scorer.py`, `severity.py`).
- **Analysis & Reporting**: `vtf/analyze/` (`audit.py`, `classify.py`, `pairs.py`, `severity.py`, `stats.py`), `vtf/demo.py`, `vtf/report.py`, `vtf/dataset.py` (unvalidated batch wrapper).
- **Architecture boundary test**: `tests/test_architecture.py` enforces no model client imports in `vtf/scene`, `vtf/render`, `vtf/questions`.

## 3. What Is Missing (Gaps)

1. **Repo Split & Serving Layer**:
   - No `/backend`, `/frontend`, `/docs`, or root `Makefile`.
   - No FastAPI service (`backend/vtf/api.py`) or API endpoints (`/api/summary`, `/api/tasks`, `/api/results`, `/api/pairs`, `/api/failures`, `/api/validation`, `/api/health`).
   - No React/Vite/TS/Tailwind frontend (`frontend/`).
   - No committed small sample dataset in `data/` for offline clean-clone demos.
2. **End-to-End Dataset Pipeline & Layout Stability**:
   - `vtf/dataset.py` does not run rendering, pixel-box extraction, re-extraction, or validation filtering; `vtf/cli.py generate` is a stub.
   - No `pipeline.py` (`build_dataset`, `bench_policies`, `export_web`) or `eval/policies.py` (`oracle`, `chance`, `pixel_reader`, `linear_misreader`).
   - Renderer (`charts.py`) does not record `plot_box` or `legend_box`, only draws single panels (`panels[0]`), ignores `dual_axis`, `resolution`, `clutter_level`, and `style.palette` on `color_similarity` properly vs `legend`, and can overflow `tight_layout` with multi-series legends/ticks.
   - `generate_scene` currently only emits `linear` y-axis, non-truncated baseline (`y_min=1`), single panel, and does not generate `dual_axis`, `stacked`, or `multi_panel` chart families or difficulty knob sweeps.
3. **Balanced Grid, Difficulty Knobs & Metrics**:
   - No balanced `skill × difficulty` grid or documented monotone difficulty knobs (`series_count`, `color_similarity`, `clutter`, `resolution`, `noise`).
   - No break-point metric (<50% accuracy knob level).
   - No misconception coverage (`explained vs other`) and collision rate reporting.
   - No `data/validation.json` summary or `data/spotcheck.csv` (40 random tasks with empty human labels).
4. **Real-Model Adapters & Strict `Answer:` Parsing**:
   - `vtf/eval/adapters.py` lacks OpenAI, Anthropic, and Google env-gated adapters, exponential backoff, dry-run cost estimator, and `vtf bench --models ...`.
   - `vtf/eval/scorer.py` parses numbers anywhere in `raw_text` rather than enforcing strict `Answer:` line extraction first and tracking format failures cleanly.
5. **Frontend Experience, Visual Verification & Submission Artifacts**:
   - No design system tokens/components, no 9 data-driven pages, no Playwright smoke tests or screenshots, no auto-generated `docs/FINDINGS.md` from real artifacts, no `v1.0` clean-clone verified README.

## 4. Ranked Fixes

| Rank | Phase | Fix | Rationale |
|---:|---|---|---|
| 1 | Phase 1 | Split into `backend/`, `frontend/`, `data/`, `docs/` + root `Makefile` + FastAPI read-only API + Vite TS scaffold | Establishes target architecture and clean contract before adding features. |
| 2 | Phase 2 | Implement `pipeline.py`, `plot_box`/`legend_box`/pixel re-extraction, layout fix (<25% rejection), balanced `skill × difficulty` grid, difficulty knobs, missing chart families (`dual_axis`, `stacked`, `multi_panel`), and `eval/policies.py` | Core validity, variation, and non-trivial benchmark generation. |
| 3 | Phase 2 | Add env-gated OpenAI/Anthropic/Google adapters, dry-run cost estimator, strict `Answer:` parsing, break-point metric, misconception coverage/collision stats, severity sensitivity test, `validation.json`, `spotcheck.csv` | Completes backend evaluation, analysis, and evidence exports. |
| 4 | Phase 3 | Build editorial Design System tokens & core UI primitives (`GlassPanel`, `Stat`, `Badge`, `DataTable`, etc.) | Ensures consistent, accessible, non-generic aesthetic across all pages. |
| 5 | Phase 4 | Implement all 9 frontend pages wired to typed API + static JSON fallback, Playwright smoke tests, and `docs/screenshots/` | Delivers complete interactive inspection, Live Scorer, and analysis UX. |
| 6 | Phase 5 | Wire `make demo` 5-task Live Scorer script, auto-generate `docs/FINDINGS.md`, rewrite `README.md`, clean-clone verify, tag `v1.0` | Ensures reproducible hackathon demo and honest submission artifacts. |
