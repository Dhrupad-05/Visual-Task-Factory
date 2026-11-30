# Findings

> Auto-generated from exported artifacts in `data/` by `python -m vtf.cli findings`.
> Never fabricate model numbers: reference policies are explicitly labeled `kind="policy"`.

## Headline Finding

**No real frontier models have been evaluated yet** (missing API keys / spend approval). Across the deterministic `linear_misreader` diagnostic policy (`79` wrong answers), controlled misconception traps explain `55.7%` of errors (`log_read_as_linear=8`, `truncated_baseline_ignored=24`, `dual_axis_confusion=6`, `stacked_cumulative_confusion=6`), and minimal-pair accuracy flips `100.0%` on `axis_type` and `baseline` shifts.

### Real-Model Evaluation Status

No real frontier model evaluations exist in `data/results.json`. To estimate spend and run real providers:

```bash
# Dry-run cost estimate (checks disk cache first)
cd backend && python -m vtf.cli bench --models openai:gpt-4o-mini,anthropic:claude-3-5-haiku-latest,google:gemini-2.0-flash --dry-run --output-dir ../data

# Run with explicit hard spend cap (requires env API keys)
cd backend && python -m vtf.cli bench --models openai:gpt-4o-mini --max-spend-usd 2.00 --output-dir ../data
```

## 1. Dataset & Validation Funnel

| Metric | Value | Source |
|---|---:|---|
| Generated candidate tasks | 444 | `data/summary.json` |
| Kept balanced tasks | 336 | `data/summary.json` |
| Rejected tasks | 0 | `data/validation.json` |
| Rejection rate | 0.00% | `data/summary.json` |
| Pixel re-extraction agreement | 100.00% | `data/validation.json` |
| Duplicate tasks detected | 0 | `data/validation.json` |

### Text-Only Necessity Baseline vs. Chance

| Skill | Total | Text-Only Accuracy | Random Chance |
|---|---:|---:|---:|
| `comparison` | 56 | 23.2% | 37.8% |
| `multi_step` | 56 | 0.0% | 0.0% |
| `reading` | 56 | 0.0% | 0.0% |
| `relational` | 56 | 39.3% | 37.8% |
| `robustness` | 56 | 80.4% | 50.0% |
| `trap_detection` | 56 | 57.1% | 50.0% |

## 2. Evaluators (Reference Policies vs. Real Models)

| Evaluator | Kind | Accuracy | 95% Wilson CI | Severity-Weighted | Format Failures |
|---|---|---:|---|---:|---:|
| `oracle` | `policy` | 100.0% | [98.9%, 100.0%] | 100.0% | 0 |
| `pixel_reader` | `policy` | 90.5% | [86.9%, 93.2%] | 89.8% | 11 |
| `linear_misreader` | `policy` | 76.5% | [71.7%, 80.7%] | 77.2% | 0 |
| `chance` | `policy` | 31.9% | [27.1%, 37.0%] | 33.6% | 0 |

## 3. Misconception Coverage & Minimal-Pair Flip Rates

- Distractor collision rate (candidates dropped due to tolerance overlap): `5.95%` (`data/failures.json`).

| Evaluator | Kind | Wrong Total | Explained | Explained Rate |
|---|---|---:|---:|---:|
| `oracle` | `policy` | 0 | 0 | 100.0% |
| `pixel_reader` | `policy` | 32 | 21 | 65.6% |
| `linear_misreader` | `policy` | 79 | 44 | 55.7% |
| `chance` | `policy` | 229 | 58 | 25.3% |

### Minimal Pairs (`data/pairs.json`)

| Evaluator | Factor Changed | Pairs | Flip Rate | Variant − Base Δ |
|---|---|---:|---:|---:|
| `oracle` | `axis_type` | 2 | 0.0% | +0.0% |
| `oracle` | `baseline` | 2 | 0.0% | +0.0% |
| `oracle` | `color_similarity` | 2 | 0.0% | +0.0% |
| `oracle` | `dual_axis` | 2 | 0.0% | +0.0% |
| `oracle` | `font_size` | 2 | 0.0% | +0.0% |
| `pixel_reader` | `axis_type` | 2 | 0.0% | +0.0% |
| `pixel_reader` | `baseline` | 2 | 0.0% | +0.0% |
| `pixel_reader` | `color_similarity` | 2 | 0.0% | +0.0% |
| `pixel_reader` | `dual_axis` | 2 | 0.0% | +0.0% |
| `pixel_reader` | `font_size` | 2 | 0.0% | +0.0% |
| `linear_misreader` | `axis_type` | 2 | 100.0% | -100.0% |
| `linear_misreader` | `baseline` | 2 | 100.0% | -100.0% |
| `linear_misreader` | `color_similarity` | 2 | 0.0% | +0.0% |
| `linear_misreader` | `dual_axis` | 2 | 0.0% | +0.0% |
| `linear_misreader` | `font_size` | 2 | 0.0% | +0.0% |
| `chance` | `axis_type` | 2 | 50.0% | -50.0% |
| `chance` | `baseline` | 2 | 50.0% | +50.0% |
| `chance` | `color_similarity` | 2 | 0.0% | +0.0% |
| `chance` | `dual_axis` | 2 | 0.0% | +0.0% |
| `chance` | `font_size` | 2 | 0.0% | +0.0% |

## 4. Claims to Verify Before Submission

| Claim | Current Value | Source File | Reproducing Command |
|---|---|---|---|
| Dataset counts & rejection rate | `336/444` kept (`0.00%` rejected) | `data/summary.json` | `cd backend && python -m vtf.cli build-data --output-dir ../data` |
| Pixel re-extraction agreement | `100.00%` | `data/validation.json` | `cd backend && python -m vtf.cli build-data --output-dir ../data` |
| Golden bad-fixture suite | 6/6 fixtures pass | `data/validation.json` | `cd backend && python -m pytest tests/test_golden_fixtures.py` |
| Policy accuracy, Wilson CIs, break-points | Recorded for 4 policies | `data/results.json` | `cd backend && python -m vtf.cli bench --output-dir ../data` |
| Misconception coverage & collision rate | `5.95%` collision | `data/failures.json` | `cd backend && python -m vtf.cli bench --output-dir ../data` |
| Human spot-check agreement | Pending human labels (40 empty rows) | `data/spotcheck.csv` | Review in Validation tab and export CSV |
| Real-model frontier accuracy | Not run yet | `data/results.json` | `cd backend && python -m vtf.cli bench --models openai:gpt-4o-mini --max-spend-usd 2.00 --output-dir ../data` |
