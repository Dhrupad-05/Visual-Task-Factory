# Reproducibility Guide

This document explains how to reproduce the Visual Task Factory dataset and
benchmark results from a clean clone. Expected output values come from actual
`data/*.json` artifacts and are verified against the committed dataset.

## Prerequisites

- Python 3.11–3.13
- Node.js 20+
- Git

## Step-by-Step Reproduction

### 1. Clone and set up

**macOS / Linux:**
```bash
git clone <repo-url> && cd "Visual Task Factory"
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
cd frontend && npm install && cd ..
```

**Windows PowerShell:**
```powershell
git clone <repo-url>; Set-Location "Visual Task Factory"
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
Set-Location frontend; npm install; Set-Location ..
```

### 2. Run tests

```bash
# macOS / Linux
cd backend && python -m pytest && cd ..
cd frontend && npm run typecheck && npm run build && cd ..
```

```powershell
# Windows PowerShell
Set-Location backend; python -m pytest; Set-Location ..
Set-Location frontend; npm run typecheck; npm run build; Set-Location ..
```

**Expected:** 67 tests pass. Frontend typecheck and build succeed with zero errors.

### 3. Build the dataset

```bash
cd backend && python -m vtf.cli build-data --output-dir ../data && cd ..
```

**Expected output:**
```
generated=444 kept=336 rejected=0 rejection_rate=0.00% agreement=100.00%
```

### 4. Verify dataset counts

```bash
# Check summary.json
python -c "import json; d=json.load(open('data/summary.json')); print(f'generated={d[\"generated\"]} kept={d[\"kept\"]} rejected={d[\"rejected\"]}  rate={d[\"rejection_rate\"]}')"
```

**Expected:** `generated=444 kept=336 rejected=0 rate=0.0`

### 5. Run benchmark (reference policies)

```bash
cd backend && python -m vtf.cli bench --output-dir ../data && cd ..
```

**Expected:** 4 reference policies evaluated (oracle, pixel_reader, linear_misreader, chance).

### 6. Generate findings

```bash
cd backend && python -m vtf.cli findings --data-dir ../data --output ../docs/FINDINGS.md && cd ..
```

### 7. Verify determinism (hash check)

The same seed (default 7) with the same Python/matplotlib versions must produce
identical images. To verify:

```bash
cd backend
python -m vtf.cli build-data --output-dir ../data_check --seed 7
python -c "
import hashlib, pathlib
for img in sorted(pathlib.Path('../data/images').glob('*.png')):
    h1 = hashlib.sha256(img.read_bytes()).hexdigest()[:16]
    img2 = pathlib.Path('../data_check/images') / img.name
    h2 = hashlib.sha256(img2.read_bytes()).hexdigest()[:16] if img2.exists() else 'MISSING'
    status = 'OK' if h1 == h2 else 'MISMATCH'
    print(f'{img.name}: {status}')
"
cd ..
```

**Expected:** Every image prints `OK`.

## Expected Artifact Counts

| Artifact | Location | Expected |
|----------|----------|----------|
| Kept tasks | `data/dataset.jsonl` | 336 lines |
| Rejected tasks | `data/rejected.jsonl` | 108 lines |
| Total generated | `data/summary.json → generated` | 444 |
| Images | `data/images/*.png` | One per unique scene + pair variant |
| Policies evaluated | `data/results.json → policies` | 4 |
| Real models evaluated | `data/results.json → models` | 0 (none run) |
| Re-extraction agreement | `data/validation.json → reextraction.agreement` | 1.0 |
| Golden fixtures | `data/validation.json → golden_fixtures` | 6/6 pass |
| Duplicates found | `data/validation.json → duplicates.duplicates_found` | 0 |
| Spot-check rows | `data/spotcheck.csv` | 40 (labels empty) |

## Reference Policy Accuracy

| Policy | Kind | Accuracy | 95% Wilson CI | SWA |
|--------|------|----------|--------------|-----|
| oracle | policy | 100.0% | [98.9%, 100.0%] | 100.0% |
| pixel_reader | policy | 90.5% | [86.9%, 93.2%] | 89.8% |
| linear_misreader | policy | 76.5% | [71.7%, 80.7%] | 77.2% |
| chance | policy | 31.9% | [27.1%, 37.0%] | 33.6% |

## Notes

- **Seed sensitivity:** Changing the seed produces a different dataset. All
  published numbers use `--seed 7`.
- **Python version:** Image hashes may differ across Python minor versions due
  to Matplotlib rendering differences. Pin to the same minor version for exact
  hash reproduction.
- **Platform differences:** Font rendering may differ between Windows, macOS,
  and Linux, potentially affecting image hashes. The dataset counts and
  statistical results will be identical.
