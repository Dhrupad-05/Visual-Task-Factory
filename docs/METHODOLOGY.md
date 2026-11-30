# Methodology

This document describes the misconception model, severity scoring, difficulty
knobs, tolerance rules, and break-point definition used in Visual Task Factory.

## Misconception Table

Each misconception represents a documented way a human or model can misread a
chart. Distractors are computed from the scene spec and placed alongside the
correct answer.

| Misconception | Trigger condition | Distractor computation |
|---------------|------------------|----------------------|
| `log_read_as_linear` | Log-scale y-axis | Linearly interpolate the pixel position as though the axis were linear |
| `truncated_baseline_ignored` | y_min > 0 (truncated baseline) | Compute percent change from y=0 instead of from y_min |
| `dual_axis_confusion` | Dual-axis chart | Read a right-axis series using the left-axis scale (or vice versa) |
| `stacked_cumulative_confusion` | Stacked bar/area chart | Report the cumulative top of the stack instead of the individual segment |
| `wrong_series` | Multiple series | Report the value of the wrong series at the same x position |
| `wrong_panel` | Multi-panel chart | Report the value from the wrong panel |
| `off_by_tick` | Any chart | Report the value at the adjacent tick mark |

## Severity Formula

Severity measures the decision-impact of a wrong answer. The formula from
`vtf.eval.severity`:

- **Correct prediction:** `severity = 0.0`
- **Numeric wrong prediction:** `severity = min(1.0, numeric_scale × |pred − truth| / |truth|)`, or `1.0` when `truth == 0`
- **Wrong prediction matching a stored misconception distractor:** `severity = distractor_penalty` (default 1.5)
- **Other wrong or unparseable prediction:** `severity = 1.0`

**Severity-weighted accuracy (SWA):** `1.0 − mean(severity)`

Sensitivity analysis sweeps `numeric_scale ∈ {0.5, 1.0, 2.0}` and
`distractor_penalty ∈ {1.0, 1.5, 2.0}` to verify ranking stability.

## Tolerance Rules

Numeric answers use a proportional tolerance:

```
tolerance = max(0.5, round(0.015 × span, 2))
```

where `span = y_max − y_min` for the relevant axis. This ensures tolerance
scales with axis range while maintaining a floor of 0.5 absolute units.

## Difficulty Knob Scales

Five monotone knobs control task difficulty. Each has a documented ordinal scale
from easiest to hardest:

| Knob | Levels (easy → hard) | Effect |
|------|---------------------|--------|
| `series_count` | 2 → 3 → 4 | More series increase visual clutter and comparison complexity |
| `color_similarity` | distinct → medium → high | Closer colours make series harder to distinguish |
| `clutter` | none → low → high | Grid lines, annotations, and axis decorations |
| `resolution` | high (800×600) → medium (640×480) → low (480×360) | Lower resolution reduces readability of fine details |
| `noise` | none → light → heavy | Gaussian noise overlaid on the rendered PNG |

Each knob value is stored per task in `difficulty.{knob_name}` within
`data/dataset.jsonl`, enabling degradation curves and break-point analysis.

## Difficulty Level Inference

A task's overall `difficulty.level` (easy, medium, hard) is inferred from its
knob combination. Tasks at the lowest knob settings are "easy"; tasks with one
or more knobs at their highest setting are "hard"; the rest are "medium".

## Break-Point Definition

A model's **break-point** for a given knob is the first monotone knob level
where accuracy drops strictly below 50%.

For example, if a model achieves 85% accuracy with `noise=none`, 60% with
`noise=light`, and 42% with `noise=heavy`, its noise break-point is `heavy`.
If accuracy never drops below 50%, the break-point is `null`.

## Minimal Pairs

Minimal pairs are scene pairs that differ in exactly one controlled factor
(`axis_type`, `baseline`, `color_similarity`, `dual_axis`, `font_size`). The
same question is asked about both scenes. A **flip** occurs when a model answers
the base scene correctly but the variant incorrectly (or vice versa).

Flip rate per factor isolates the causal effect of that visual manipulation on
model accuracy.

## Validation Pipeline

Every generated task passes through 6 independent validators before entering
the kept dataset:

1. **Pixel-box evidence** (`validate/evidence.py`): Plot box, marks, ticks, and
   legend must lie within canvas bounds without occlusion.
2. **Pixel re-extraction** (`validate/pixel.py`, `validate/reextract.py`):
   Recovers numeric values from the rendered PNG and verifies agreement with
   the spec-computed answer within tolerance.
3. **Choice ambiguity** (`validate/ambiguity.py`): Rejects comparison tasks whose
   top-two margin falls below 5% of panel range.
4. **Image necessity** (`validate/necessity.py`): Flags tasks answerable from
   text alone by checking a text-only baseline against random chance per skill.
5. **Deduplication** (`validate/duplicates.py`): Rejects duplicate question text
   within the same scene.
6. **Golden fixtures** (`validate/golden.py`): Verifies 6 hand-crafted bad/good
   fixtures produce expected pass/reject outcomes.
