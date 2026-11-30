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

