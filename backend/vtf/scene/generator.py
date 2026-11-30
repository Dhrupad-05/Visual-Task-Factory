"""Seeded synthetic chart scene generation across families and difficulty knobs."""

import random

from vtf.schemas import AxisSpec, PanelSpec, SceneSpec, SeriesSpec, StyleSpec

CHART_FAMILIES = ("bar", "line", "scatter", "dual_axis", "stacked", "multi_panel")

PALETTES: dict[str, list[str]] = {
    "distinct": ["#1f77b4", "#d62728", "#2ca02c", "#ff7f0e", "#9467bd", "#17becf"],
    "medium": ["#2b5c8f", "#4a89aa", "#c26a3d", "#6e9f6e", "#8f6aa8", "#4e9fa6"],
    "high": ["#2d4f6c", "#3a6589", "#4b7ba3", "#5e90ba", "#72a4cf", "#88b7df"],
}

RESOLUTION_DIMS: dict[str, tuple[int, int]] = {
    "high": (800, 600),
    "medium": (640, 480),
    "low": (480, 360),
}

DIFFICULTY_KNOB_LEVELS: dict[str, tuple[str | int, ...]] = {
    "series_count": (2, 3, 4),
    "color_similarity": ("distinct", "medium", "high"),
    "clutter": ("none", "low", "high"),
    "resolution": ("high", "medium", "low"),
    "noise": ("none", "light", "heavy"),
}


def _infer_difficulty_level(
    *,
    n_series: int,
    color_similarity: str,
    clutter: str,
    resolution: str,
    noise: str,
) -> str:
    score = 0
    if n_series >= 4:
        score += 2
    elif n_series == 3:
        score += 1
    score += {"distinct": 0, "medium": 1, "high": 2}[color_similarity]
    score += {"none": 0, "low": 1, "high": 2}[clutter]
    score += {"high": 0, "medium": 1, "low": 2}[resolution]
    score += {"none": 0, "light": 1, "heavy": 2}[noise]
    if score <= 2:
        return "easy"
    if score <= 6:
        return "medium"
    return "hard"


def _make_values(rng: random.Random, *, n_series: int, n_points: int, y_type: str, truncated: bool) -> list[list[float]]:
    if y_type == "log":
        return [
            [round(10 ** rng.uniform(0.3, 2.2), 2) for _ in range(n_points)]
            for _ in range(n_series)
        ]
    if truncated:
        base = rng.uniform(45.0, 75.0)
        return [
            [round(base + rng.uniform(2.0, 28.0), 2) for _ in range(n_points)]
            for _ in range(n_series)
        ]
    return [
        [round(rng.uniform(8.0, 95.0), 2) for _ in range(n_points)]
        for _ in range(n_series)
    ]


def _make_panel(
    rng: random.Random,
    *,
    chart_type: str,
    n_series: int,
    n_points: int,
    palette: list[str],
    y_type: str,
    truncated: bool,
    clutter: str,
    title: str | None = None,
) -> PanelSpec:
    values_by_series = _make_values(
        rng,
        n_series=n_series,
        n_points=n_points,
        y_type=y_type,
        truncated=truncated,
    )
    if chart_type == "dual_axis":
        # Series 0 uses left axis [10..100], remaining series use right axis [200..1800].
        values_by_series[0] = [round(rng.uniform(15.0, 95.0), 2) for _ in range(n_points)]
        for idx in range(1, n_series):
            values_by_series[idx] = [round(rng.uniform(250.0, 1750.0), 2) for _ in range(n_points)]

    markers = ["o", "s", "^", "D", "v", "P"]
    series = [
        SeriesSpec(
            name=f"Series {index + 1}",
            color=palette[index],
            marker=markers[index % len(markers)],
            values=values,
            axis="right" if (chart_type == "dual_axis" and index > 0) else "left",
        )
        for index, values in enumerate(values_by_series)
    ]

    if chart_type == "dual_axis":
        left_max = max(series[0].values)
        right_max = max(v for s in series[1:] for v in s.values)
        axes = AxisSpec(
            x_type="categorical",
            y_type="linear",
            y_min=0.0,
            y_max=round(left_max * 1.25, 2),
            truncated=False,
            dual_axis=True,
            right_y_type="linear",
            right_y_min=0.0,
            right_y_max=round(right_max * 1.25, 2),
        )
    elif chart_type == "stacked":
        stack_totals = [sum(s.values[p] for s in series) for p in range(n_points)]
        axes = AxisSpec(
            x_type="categorical",
            y_type="linear",
            y_min=0.0,
            y_max=round(max(stack_totals) * 1.2, 2),
            truncated=False,
        )
    else:
        all_vals = [v for vals in values_by_series for v in vals]
        minimum = min(all_vals)
        maximum = max(all_vals)
        if y_type == "log":
            y_min = 1.0
            y_max = round(max(120.0, maximum * 1.6), 2)
        elif truncated:
            y_min = round(max(5.0, minimum * 0.78), 2)
            y_max = round(maximum + (maximum - y_min) * 0.35, 2)
        else:
            y_min = 0.0
            y_max = round(maximum * 1.22, 2)
        axes = AxisSpec(
            x_type="categorical",
            y_type=y_type,  # type: ignore[arg-type]
            y_min=y_min,
            y_max=y_max,
            truncated=truncated,
        )

    annotations: list[str] = []
    if clutter == "low":
        annotations = [f"Note: n={n_points}"]
    elif clutter == "high":
        annotations = [f"Q{idx + 1} ref" for idx in range(min(3, n_points))]

    return PanelSpec(
        axes=axes,
        series=series,
        x_labels=[f"Q{index + 1}" for index in range(n_points)],
        legend_labels=[item.name for item in series],
        annotations=annotations,
        title=title,
    )


def generate_scene(
    *,
    seed: int,
    chart_type: str = "bar",
    n_series: int = 2,
    n_points: int = 5,
    axis_type: str = "linear",
    truncated: bool = False,
    color_similarity: str = "distinct",
    clutter: str = "none",
    resolution: str = "high",
    noise: str = "none",
    difficulty_level: str | None = None,
) -> SceneSpec:
    """Generate one deterministic scene from a seed and bounded difficulty knobs."""

    if chart_type not in CHART_FAMILIES:
        raise ValueError(f"chart_type must be one of {CHART_FAMILIES}")
    if not 1 <= n_series <= len(PALETTES["distinct"]):
        raise ValueError(f"n_series must be between 1 and {len(PALETTES['distinct'])}")
    if chart_type in {"dual_axis", "stacked"} and n_series < 2:
        raise ValueError(f"{chart_type} requires n_series >= 2")
    if not 1 <= n_points <= 50:
        raise ValueError("n_points must be between 1 and 50")
    if axis_type not in {"linear", "log"}:
        raise ValueError("axis_type must be linear or log")
    if color_similarity not in PALETTES:
        raise ValueError(f"color_similarity must be one of {tuple(PALETTES)}")
    if clutter not in {"none", "low", "high"}:
        raise ValueError("clutter must be none, low, or high")
    if resolution not in RESOLUTION_DIMS:
        raise ValueError(f"resolution must be one of {tuple(RESOLUTION_DIMS)}")
    if noise not in {"none", "light", "heavy"}:
        raise ValueError("noise must be none, light, or heavy")

    y_type = "linear" if chart_type in {"dual_axis", "stacked"} else axis_type
    effective_truncated = False if chart_type in {"dual_axis", "stacked"} or y_type == "log" else truncated
    palette = PALETTES[color_similarity][:n_series]
    rng = random.Random(seed)

    if chart_type == "multi_panel":
        panels = [
            _make_panel(
                rng,
                chart_type="bar",
                n_series=n_series,
                n_points=n_points,
                palette=palette,
                y_type=y_type,
                truncated=effective_truncated,
                clutter=clutter,
                title="Panel A",
            ),
            _make_panel(
                rng,
                chart_type="bar",
                n_series=n_series,
                n_points=n_points,
                palette=palette,
                y_type=y_type,
                truncated=effective_truncated,
                clutter=clutter,
                title="Panel B",
            ),
        ]
    else:
        panels = [
            _make_panel(
                rng,
                chart_type=chart_type,
                n_series=n_series,
                n_points=n_points,
                palette=palette,
                y_type=y_type,
                truncated=effective_truncated,
                clutter=clutter,
            )
        ]

    level = difficulty_level or _infer_difficulty_level(
        n_series=n_series,
        color_similarity=color_similarity,
        clutter=clutter,
        resolution=resolution,
        noise=noise,
    )
    font_size = 11 if resolution == "low" else 12
    reported_axis = "dual_axis" if chart_type == "dual_axis" else ("truncated" if effective_truncated else y_type)

    return SceneSpec(
        id=f"scene-{seed}",
        seed=seed,
        chart_type=chart_type,  # type: ignore[arg-type]
        panels=panels,
        style=StyleSpec(
            font_size=font_size,
            palette=palette,
            grid=True,
            noise=noise,
            resolution=resolution,
            clutter_level=clutter,
        ),
        knobs={
            "n_series": n_series,
            "series_count": n_series,
            "n_points": n_points,
            "axis_type": reported_axis,
            "color_similarity": color_similarity,
            "clutter": clutter,
            "resolution": resolution,
            "noise": noise,
            "chart_type": chart_type,
            "level": level,
        },
    )
