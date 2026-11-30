# Engineering Decisions Log

Decisions made autonomously during Visual Task Factory development are recorded here with rationale and scope.

## Phase 0: Audit

- **Baseline state discrepancy**: The repository starts from the 7-phase `vtf/` prototype (`56 passed` tests) rather than an already-split `backend/vtf/` layout. Phase 1 performs the split into `backend/`, `frontend/`, `data/`, `docs/` while preserving all 56 existing tests and the `test_architecture.py` boundary rule.
- **Documentation reference**: Because `docs/TRACK2_*.md` files are absent from the repo, `AGENTS.md` and the Phase 0–5 specification serve as the authoritative contract.
- **Dirty working tree cleanup**: Existing local scratch directories (`data/phase2_samples`, `data/phase7_demo`, `data/phase7_report`, `data/phase6_audit.jsonl`) were untracked remnants from earlier manual runs; Phase 1 will establish a clean `data/` layout with `.gitignore` protecting large generated artifacts while committing a small offline demo sample set.

## Phase 1: Frontend / Backend Split

- **Package & API boundary**: `vtf/` and `tests/` moved to `backend/vtf/` and `backend/tests/`. `backend/vtf/api.py` only reads exported JSON/JSONL/PNG artifacts and calls `vtf.eval.scorer` / `vtf.analyze.classify` / `vtf.eval.severity` for `POST /api/score`; `test_api_does_not_import_pipeline_generation_modules` enforces that `api.py` never imports `scene`, `render`, `questions`, `dataset`, or `pipeline`.
- **Clean-clone offline demo & fallback**: `data/*` is gitignored except `data/sample/` (6 deterministic tasks across bar/line/scatter), mirrored to `frontend/public/sample/`. `api.py` falls back to `data/sample/` when `data/dataset.jsonl` has not been built yet, and `frontend/src/api/client.ts` falls back to `/sample/*.json` when the backend is unreachable.
- **Windows `make` note**: GNU `make` is not installed in the host Windows PATH; `Makefile` provides standard targets (`setup`, `test`, `build-data`, `bench`, `api`, `web`, `demo`) for POSIX/WSL/Git-Make environments, and all underlying commands run identically via PowerShell/Python.
- **Default API port `8001`**: Port `8000` is occupied on the development host, so `Makefile` and `frontend/vite.config.ts` default to `API_PORT=8001` (configurable via `VTF_API_PORT`).

## Phase 2: Backend Validity, Variation, and Evaluation

- **Layout fix (`box_out_of_canvas`)**: Matplotlib's default `AutoLocator` emits ticks outside `ylim`, and in-plot `axis.legend()` overlapped data marks or clipped at smaller resolutions (`480x360`). Using `layout="constrained"` with `figure.legend(loc="outside upper center", ...)` and filtering tick boxes to visible ticks inside axis limits drops layout rejections well below 25% without weakening `validate_evidence`.
- **Chart families (`dual_axis`, `stacked`, `multi_panel`)**: All three families are implemented in `scene/generator.py` and `render/charts.py` with dedicated misconceptions (`dual_axis_confusion`, `stacked_cumulative_confusion`, `wrong_panel`) and pixel-grounded re-extraction in `validate/pixel.py`.
- **Monotone difficulty knobs**: Five documented knobs (`series_count`: `2 -> 3 -> 4`; `color_similarity`: `distinct -> medium -> high`; `clutter`: `none -> low -> high`; `resolution`: `high (800x600) -> medium (640x480) -> low (480x360)`; `noise`: `none -> light -> heavy`) are stored per scene and per task for degradation curves and break-points (first level with accuracy `< 0.50`).
- **Severity formula**:
  - Correct prediction: `severity = 0.0`
  - Numeric wrong prediction: `severity = min(1.0, numeric_scale * |pred - truth| / |truth|)` (or `1.0` when `truth == 0`)
  - Non-numeric wrong prediction matching a stored misconception distractor: `severity = distractor_penalty` (default `1.5`)
  - Other wrong or unparseable prediction: `severity = 1.0`
  - Model decision-weighted score: `1.0 - mean(severity)`. Sensitivity checks sweep `numeric_scale in {0.5, 1.0, 2.0}` and `distractor_penalty in {1.0, 1.5, 2.0}`.
- **Real-model adapters**: OpenAI, Anthropic, and Google adapters use `httpx` REST calls gated strictly on `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, and `GOOGLE_API_KEY`/`GEMINI_API_KEY`, routed through `DiskCache`, `Budget`, exponential backoff, and strict `Answer:` parsing. Missing keys skip cleanly with no fabricated scores.

## Phase 3: Editorial Design System

- **Tokens & palette**: Single CSS-variable source in `frontend/src/styles/tokens.css` mapped into `frontend/tailwind.config.js`. Deep graphite `#0B0F14` / warm bone `#EDE8DF` dark-light inversion, single amber accent `#F2A33A`, semantic teal `#3FB6A8` (correct) and clay red `#D9553F` (wrong), zero violet/indigo/rainbow gradients.
- **Restrained glassmorphism**: `.vtf-glass` / `.vtf-glass-strong` reserved for floating nav, filters, drawers, and tooltips with `prefers-reduced-transparency: reduce` and `prefers-reduced-motion: reduce` fallbacks.
- **Typography & primitives**: `Instrument Serif` + `Inter Tight` + `JetBrains Mono` paired with 10 accessible UI primitives under `frontend/src/components/ui/`.

## Phase 4: Data-Driven Frontend Pages & Visual Verification

- **9 pages wired through `apiClient`**: Overview, Task Explorer (with exact SVG pixel-box overlay & spec-field derivation highlight), Live Scorer (5-task cached script, tolerance-band SVG number line, API + client fallback), Results (Skill × Evaluator heatmap with Wilson CI tooltips, knob degradation curves, break-points, explicit `reference policy` badges + honest empty state for frontier models), Failure Lab, Minimal Pairs (with interactive range slider compare), Decision Impact, Validation (with localStorage-backed human spot-check tool & CSV export), and About/Method.
- **Playwright smoke gate**: `scripts/playwright_smoke.py` verifies all 9 pages, 360px mobile layout, Task Explorer drawer, Live Scorer right-vs-wrong separation, zero console/page errors, and exports screenshots to `docs/screenshots/`.

## Phase 5: Demo, Findings, README, and Clean-Clone Release

- **Automated `docs/FINDINGS.md`**: `vtf.report.generate_findings_markdown` generates tables, the headline finding, and the claims-to-verify table directly from `data/*.json`, keeping `models=[]` honest until real API keys are provided.
- **Zero-backend offline demo**: `frontend/public/sample/` mirrors the built dataset + PNGs so `frontend` works both behind `make demo` (`api.py` on `:8001`) and as a standalone static site.
- **Clean-clone verification**: Verified by cloning `HEAD` into a fresh temporary directory and executing the README test/build commands end-to-end before tagging `v1.0`.

