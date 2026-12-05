# Visual Task Factory (Track 2 — Chart Forensics)

Visual Task Factory generates deterministic synthetic chart images, spec-grounded questions and reference answers, misconception distractors, controlled minimal pairs, and severity-weighted multimodal failure analysis.

## One-Command Setup & Run

Requires **Python 3.11–3.13** and **Node.js 20+**.

```bash
# Install backend + frontend dependencies
make setup

# Run all backend tests + frontend typecheck & production build
make test

# Build balanced dataset, validation.json, pairs.json, spotcheck.csv (into data/)
make build-data

# Evaluate reference policies + generate docs/FINDINGS.md
make bench

# Launch backend API + frontend web app (opens Live Scorer on 5-task cached script)
make demo
```

> **Windows PowerShell (without GNU `make`):**
> ```powershell
> cd backend; python -m pytest; python -m vtf.cli build-data --output-dir ../data; python -m vtf.cli bench --output-dir ../data; python -m vtf.cli findings --data-dir ../data --output ../docs/FINDINGS.md; cd ..
> cd frontend; npm install; npm run typecheck; npm run build; cd ..
> ```

### Real Frontier Model Evaluation

Real model adapters (`OpenAIAdapter`, `AnthropicAdapter`, `GoogleAdapter`, and `GroqAdapter`) use a website-managed credential when one is saved; otherwise they fall back to `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY` (then `GEMINI_API_KEY`), or `GROQ_API_KEY`. Without a credential, real models are skipped cleanly and the UI displays reference policies (`kind="policy"`) alongside an honest empty state.

### Provider credentials

The local Provider Settings page stores website-managed API keys through Python `keyring` in the operating system credential manager (Windows Credential Locker on Windows). Keys are not written to project files, experiment records, or browser storage. A website-managed credential takes precedence over its environment variable. Removing it restores the environment fallback. Google uses `GOOGLE_API_KEY` before `GEMINI_API_KEY` when both are set.

If the OS credential manager is unavailable or Python keyring selects a non-OS/plaintext backend, saving credentials fails with a clear error; Visual Task Factory does not fall back to plaintext storage. Environment variables remain available for deployment and backward compatibility. The application server should remain bound to loopback (`127.0.0.1`); credential-changing routes accept only configured loopback browser origins.

Install the secure storage dependency in the backend environment with:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

```bash
cd backend
python -m vtf.cli bench --models openai:gpt-4o-mini --dry-run --output-dir ../data
python -m vtf.cli bench --models openai:gpt-4o-mini --max-spend-usd 2.00 --output-dir ../data
```

## Architecture

```mermaid
flowchart LR
  Scene["SceneSpec + Minimal Pairs\n(backend/vtf/scene)"] --> Render["Agg Renderer + Pixel Boxes\n(backend/vtf/render)"]
  Render --> Questions["6-Skill Templates + Pure Answers\n(backend/vtf/questions)"]
  Questions --> Validate["Pixel Re-extraction + Validators\n(backend/vtf/validate)"]
  Validate --> Data["Exported Artifacts\n(data/ + frontend/public/sample)"]
  Data --> Eval["Cached & Budgeted Eval\n(backend/vtf/eval + analyze)"]
  Eval --> Data
  Data --> API["Thin FastAPI Server\n(backend/vtf/api.py :8001)"]
  API --> Web["React + Vite + Tailwind UI\n(frontend/ :5173)"]
  Data -. "offline static fallback" .-> Web
```

## Validation Methodology

Every candidate task passes independent checks before entering `data/dataset.jsonl`:

1. **Pixel-box evidence (`validate/evidence.py`)**: `plot_box`, `marks`, `ticks`, and `legend_box` must lie strictly within canvas bounds without mark-legend occlusion.
2. **Pixel re-extraction (`validate/pixel.py`, `validate/reextract.py`)**: Recovers numeric values, bar comparisons, dual-axis scales, and stacked segments back from the rendered PNG and plot geometry (`agreement = 100.0%`).
3. **Choice margin (`validate/ambiguity.py`)**: Rejects `comparison` tasks whose top-two margin is below `5%` of panel range.
4. **Image necessity (`validate/necessity.py`, `validate/golden.py`)**: Flags text-answerable prompts and compares a text-only baseline against chance per skill.
5. **Deduplication & golden fixtures (`validate/duplicates.py`, `validate/golden.py`)**: Rejects duplicate prompts and verifies 6 documented bad/good golden fixtures.
6. **Human spot-check (`data/spotcheck.csv`)**: Exports 40 random kept tasks with empty `human_agree` / `notes` columns for manual review in the **Validation** tab.

## Honest Limitations

- **Synthetic charts only:** Rendered with Matplotlib (`Agg`) across 6 chart families (`bar`, `line`, `scatter`, `dual_axis`, `stacked`, `multi_panel`); not a substitute for real-world BI dashboard screenshots.
- **Policies vs. frontier models:** Reference policies (`oracle`, `pixel_reader`, `linear_misreader`, `chance`) are explicitly tagged `kind="policy"` and verify diagnostic separation—they do not represent measured frontier VLM accuracy until real API keys and spend approval are supplied.
- **Tolerance & severity choices:** Numeric tolerance scales proportionally with axis span (`max(0.5, 1.5% of span)`); severity weights (`numeric_scale=1.0`, `distractor_penalty=1.5`) are documented with ranking sensitivity tables in `docs/DECISIONS.md` and `docs/FINDINGS.md`.
- **Human spot-check labels:** Left intentionally empty in `data/spotcheck.csv` for human review.

## Repository Layout

- `backend/vtf/` — Core deterministic pipeline (`scene`, `render`, `questions`, `validate`, `eval`, `analyze`, `pipeline`, `api`, `cli`)
- `backend/tests/` — Unit, boundary, golden-fixture, pipeline, and API tests
- `frontend/` — Vite + React + TypeScript + Tailwind 9-page UI with static JSON fallback
- `data/` — Generated artifacts (gitignored except committed `data/sample/`)
- `docs/` — `AUDIT.md`, `DECISIONS.md`, `FINDINGS.md`, `screenshots/`
