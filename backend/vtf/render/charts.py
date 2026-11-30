"""Deterministic Matplotlib chart renderer with constrained layout and pixel boxes."""

from dataclasses import dataclass, field
import math
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.image as mpimg
import matplotlib.pyplot as plt
import numpy as np

from vtf.render.boxes import PixelBox
from vtf.render.effects import apply_effects
from vtf.scene.generator import RESOLUTION_DIMS
from vtf.schemas import PanelSpec, SceneSpec


@dataclass(frozen=True)
class RenderResult:
    """Rendered image dimensions, named pixel evidence, and mark metadata."""

    image_path: Path
    width: int
    height: int
    boxes: dict[str, list[PixelBox]]
    mark_meta: list[dict[str, Any]] = field(default_factory=list)


def _display_box_to_pixel_box(
    bounds: tuple[float, float, float, float], width: int, height: int
) -> PixelBox:
    x, y, box_width, box_height = bounds
    if not all(math.isfinite(value) for value in bounds):
        return PixelBox(0.0, 0.0, 0.0, 0.0)
    return PixelBox(x, height - (y + box_height), x + box_width, height - y)


def _record_artist_box(artist: object, renderer: object, width: int, height: int) -> PixelBox:
    bounds = artist.get_window_extent(renderer).bounds  # type: ignore[attr-defined]
    return _display_box_to_pixel_box(bounds, width, height)


def _visible_tick_boxes(axis: Any, renderer: object, width: int, height: int) -> list[PixelBox]:
    boxes: list[PixelBox] = []
    ymin, ymax = axis.get_ylim()
    xmin, xmax = axis.get_xlim()
    for label in axis.get_xticklabels():
        if not label.get_text() or not label.get_visible():
            continue
        x_pos = label.get_position()[0]
        if x_pos < xmin - 1.0 or x_pos > xmax + 1.0:
            continue
        boxes.append(_record_artist_box(label, renderer, width, height))
    for label in axis.get_yticklabels():
        if not label.get_text() or not label.get_visible():
            continue
        y_pos = label.get_position()[1]
        if y_pos < ymin - 1e-9 or y_pos > ymax + 1e-9:
            continue
        boxes.append(_record_artist_box(label, renderer, width, height))
    return boxes


def _draw_panel(
    axis: Any,
    panel: PanelSpec,
    *,
    chart_type: str,
    palette: list[str],
    font_size: int,
    grid: bool,
) -> tuple[list[tuple[int, int, str, object, str]], Any | None]:
    """Draw one panel and return mark descriptors plus optional right axis."""

    axis.set_facecolor("white")
    axis.set_ylim(panel.axes.y_min, panel.axes.y_max)
    if panel.axes.y_type == "log":
        axis.set_yscale("log")
    if grid:
        axis.grid(True, alpha=0.25)

    n_points = len(panel.series[0].values)
    x_values = np.arange(n_points)
    right_axis = None
    if chart_type == "dual_axis" and panel.axes.dual_axis:
        right_axis = axis.twinx()
        r_min = panel.axes.right_y_min if panel.axes.right_y_min is not None else panel.axes.y_min
        r_max = panel.axes.right_y_max if panel.axes.right_y_max is not None else panel.axes.y_max
        right_axis.set_ylim(r_min, r_max)
        if panel.axes.right_y_type == "log":
            right_axis.set_yscale("log")
        right_axis.tick_params(labelsize=max(8, font_size - 1), colors=palette[min(1, len(palette) - 1)])
        axis.tick_params(axis="y", colors=palette[0])

    mark_descriptors: list[tuple[int, int, str, object, str]] = []
    if chart_type == "stacked":
        bottoms = np.zeros(n_points, dtype=float)
        for s_idx, series in enumerate(panel.series):
            vals = np.array(series.values, dtype=float)
            bars = axis.bar(
                x_values,
                vals,
                bottom=bottoms,
                width=0.58,
                color=palette[s_idx],
                label=series.name,
            )
            for p_idx, patch in enumerate(bars.patches):
                mark_descriptors.append((s_idx, p_idx, "left", patch, "bar"))
            bottoms = bottoms + vals
    elif chart_type == "bar":
        group_width = 0.78
        bar_width = group_width / len(panel.series)
        bar_bottom = panel.axes.y_min
        bar_heights = [max(0.0, v - bar_bottom) for v in []]
        for s_idx, series in enumerate(panel.series):
            positions = x_values - group_width / 2 + bar_width * (s_idx + 0.5)
            bar_heights = [max(0.0, v - bar_bottom) for v in series.values]
            bars = axis.bar(
                positions,
                bar_heights,
                bottom=bar_bottom,
                width=bar_width,
                color=palette[s_idx],
                label=series.name,
            )
            for p_idx, patch in enumerate(bars.patches):
                mark_descriptors.append((s_idx, p_idx, "left", patch, "bar"))
    elif chart_type == "dual_axis":
        for s_idx, series in enumerate(panel.series):
            target_ax = right_axis if (series.axis == "right" and right_axis is not None) else axis
            target_ax.plot(
                x_values,
                series.values,
                marker=series.marker,
                linewidth=2.0,
                color=palette[s_idx],
                label=series.name,
            )
            for p_idx in range(n_points):
                mark_descriptors.append((s_idx, p_idx, series.axis, target_ax, "point"))
    else:
        for s_idx, series in enumerate(panel.series):
            if chart_type == "line":
                axis.plot(
                    x_values,
                    series.values,
                    marker=series.marker,
                    linewidth=2.0,
                    color=palette[s_idx],
                    label=series.name,
                )
            else:
                axis.scatter(
                    x_values,
                    series.values,
                    color=palette[s_idx],
                    marker=series.marker,
                    s=46,
                    label=series.name,
                )
            for p_idx in range(n_points):
                mark_descriptors.append((s_idx, p_idx, "left", axis, "point"))

    axis.set_xticks(x_values)
    axis.set_xticklabels(panel.x_labels or [str(x) for x in x_values])
    axis.tick_params(labelsize=max(8, font_size - 1))
    if panel.title:
        axis.set_title(panel.title, fontsize=font_size, pad=6)
    for idx, note in enumerate(panel.annotations[:3]):
        axis.text(
            0.03,
            0.94 - idx * 0.08,
            note,
            transform=axis.transAxes,
            fontsize=max(7, font_size - 4),
            color="#555555",
            va="top",
        )
    return mark_descriptors, right_axis


def render_scene(
    scene: SceneSpec,
    output_path: Path,
    *,
    width: int | None = None,
    height: int | None = None,
) -> RenderResult:
    """Render a scene spec with constrained layout and record pixel evidence."""

    default_w, default_h = RESOLUTION_DIMS.get(scene.style.resolution, (800, 600))
    w = width if width is not None else default_w
    h = height if height is not None else default_h
    if w <= 0 or h <= 0:
        raise ValueError("width and height must be positive")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    dpi = 100
    n_panels = len(scene.panels)
    figure, axes_obj = plt.subplots(
        1,
        n_panels,
        figsize=(w / dpi, h / dpi),
        dpi=dpi,
        layout="constrained",
    )
    figure.get_layout_engine().set(w_pad=0.06, h_pad=0.06, wspace=0.08)
    axes_list = [axes_obj] if n_panels == 1 else list(axes_obj)

    try:
        figure.patch.set_facecolor("white")
        palette = scene.style.palette or [series.color for series in scene.panels[0].series]
        all_panel_marks: list[tuple[int, list[tuple[int, int, str, object, str]], Any | None]] = []

        for p_idx, (axis, panel) in enumerate(zip(axes_list, scene.panels)):
            p_palette = palette if len(palette) >= len(panel.series) else [s.color for s in panel.series]
            descriptors, right_ax = _draw_panel(
                axis,
                panel,
                chart_type=scene.chart_type if scene.chart_type != "multi_panel" else "bar",
                palette=p_palette,
                font_size=scene.style.font_size,
                grid=scene.style.grid,
            )
            all_panel_marks.append((p_idx, descriptors, right_ax))

        # Collect legend handles from panel 0 (including right axis if dual_axis).
        handles, labels = axes_list[0].get_legend_handles_labels()
        if all_panel_marks[0][2] is not None:
            rh, rl = all_panel_marks[0][2].get_legend_handles_labels()
            handles.extend(rh)
            labels.extend(rl)
        legend = None
        if handles and (scene.panels[0].legend_labels or len(handles) > 1):
            legend = figure.legend(
                handles,
                labels,
                loc="outside upper center",
                ncol=min(len(handles), 4),
                frameon=False,
                fontsize=max(8, scene.style.font_size - 2),
            )

        figure.canvas.draw()
        renderer = figure.canvas.get_renderer()
        boxes: dict[str, list[PixelBox]] = {
            "marks": [],
            "ticks": [],
            "labels": [],
            "legend": [],
            "plot_box": [],
            "legend_box": [],
        }
        mark_meta: list[dict[str, Any]] = []

        for p_idx, descriptors, right_ax in all_panel_marks:
            axis = axes_list[p_idx]
            panel = scene.panels[p_idx]
            plot_box = _record_artist_box(axis, renderer, w, h)
            boxes["plot_box"].append(plot_box)
            boxes["ticks"].extend(_visible_tick_boxes(axis, renderer, w, h))
            if right_ax is not None:
                boxes["ticks"].extend(_visible_tick_boxes(right_ax, renderer, w, h))
            if axis.xaxis.label.get_text():
                boxes["labels"].append(_record_artist_box(axis.xaxis.label, renderer, w, h))

            for s_idx, p_idx_pt, axis_side, artist_or_ax, kind in descriptors:
                if kind == "bar":
                    box = _record_artist_box(artist_or_ax, renderer, w, h)
                    y_px = box.y0
                else:
                    y_val = panel.series[s_idx].values[p_idx_pt]
                    display_x, display_y = artist_or_ax.transData.transform((p_idx_pt, y_val))
                    radius = max(3.0, scene.style.font_size / 2)
                    box = _display_box_to_pixel_box(
                        (display_x - radius, display_y - radius, radius * 2, radius * 2),
                        w,
                        h,
                    )
                    y_px = h - display_y
                boxes["marks"].append(box)
                mark_meta.append(
                    {
                        "panel_index": p_idx,
                        "series_index": s_idx,
                        "point_index": p_idx_pt,
                        "axis_side": axis_side,
                        "y_px": float(y_px),
                        "box": box,
                    }
                )

        if legend is not None:
            boxes["legend"] = [_record_artist_box(text, renderer, w, h) for text in legend.get_texts()]
            boxes["legend_box"] = [_record_artist_box(legend, renderer, w, h)]

        raw = figure.canvas.buffer_rgba().tobytes()
        raw = apply_effects(
            raw,
            width=w,
            height=h,
            noise=scene.style.noise,
            seed=scene.seed,
        )
        image = np.frombuffer(raw, dtype=np.uint8).reshape((h, w, 4))
        mpimg.imsave(output_path, image, format="png", metadata={"Software": "Visual Task Factory"})
    finally:
        plt.close(figure)
    return RenderResult(output_path, w, h, boxes, mark_meta=mark_meta)
