# Engineering Decisions Log

Decisions made autonomously during Visual Task Factory development are recorded here with rationale and scope.

## Phase 0: Audit

- **Baseline state discrepancy**: The repository starts from the 7-phase `vtf/` prototype (`56 passed` tests) rather than an already-split `backend/vtf/` layout. Phase 1 performs the split into `backend/`, `frontend/`, `data/`, `docs/` while preserving all 56 existing tests and the `test_architecture.py` boundary rule.
- **Documentation reference**: Because `docs/TRACK2_*.md` files are absent from the repo, `AGENTS.md` and the Phase 0–5 specification serve as the authoritative contract.
- **Dirty working tree cleanup**: Existing local scratch directories (`data/phase2_samples`, `data/phase7_demo`, `data/phase7_report`, `data/phase6_audit.jsonl`) were untracked remnants from earlier manual runs; Phase 1 will establish a clean `data/` layout with `.gitignore` protecting large generated artifacts while committing a small offline demo sample set.
