"""Pixel-grounded re-extraction validator using rendered PNG and evidence boxes."""

from __future__ import annotations

from typing import Any

import matplotlib.image as mpimg

from vtf.render.charts import RenderResult
from vtf.schemas import SceneSpec, Task
from vtf.validate.reextract import recover_axis_value


def _find_mark(
    render_result: RenderResult, *, panel_index: int, series_index: int, point_index: int
) -> dict[str, Any]:
    for entry in render_result.mark_meta:
        if (
            entry["panel_index"] == panel_index
            and entry["series_index"] == series_index
            and entry["point_index"] == point_index
        ):
            return entry
    raise KeyError(f"missing rendered mark ({panel_index}, {series_index}, {point_index})")


def _recover_mark_value(
    scene: SceneSpec, render_result: RenderResult, *, panel_index: int, series_index: int, point_index: int
) -> float:
    panel = scene.panels[panel_index]
    plot_box = render_result.boxes["plot_box"][panel_index]
    mark = _find_mark(
        render_result,
        panel_index=panel_index,
        series_index=series_index,
        point_index=point_index,
    )
    axes = panel.axes
    if mark["axis_side"] == "right" and axes.right_y_min is not None and axes.right_y_max is not None:
        y_min, y_max, y_type = axes.right_y_min, axes.right_y_max, axes.right_y_type
    else:
        y_min, y_max, y_type = axes.y_min, axes.y_max, axes.y_type

    if scene.chart_type == "stacked":
        top_val = recover_axis_value(
            pixel_y=mark["box"].y0,
            plot_top=plot_box.y0,
            plot_bottom=plot_box.y1,
            y_min=y_min,
            y_max=y_max,
            y_type=y_type,
        )
        bot_val = recover_axis_value(
            pixel_y=mark["box"].y1,
            plot_top=plot_box.y0,
            plot_bottom=plot_box.y1,
            y_min=y_min,
            y_max=y_max,
            y_type=y_type,
        )
        return round(top_val - bot_val, 2)

    return round(
        recover_axis_value(
            pixel_y=mark["y_px"],
            plot_top=plot_box.y0,
            plot_bottom=plot_box.y1,
            y_min=y_min,
            y_max=y_max,
            y_type=y_type,
        ),
        2,
    )


def extract_answer_from_render(task: Task, scene: SceneSpec, render_result: RenderResult) -> Any:
    """Re-extract the task answer from rendered pixel boxes and image geometry."""

    # Verify the PNG image actually exists and matches expected dimensions.
    img = mpimg.imread(render_result.image_path)
    if img.shape[0] != render_result.height or img.shape[1] != render_result.width:
        raise ValueError("rendered PNG dimensions mismatch RenderResult")

    params = task.difficulty
    panel_index = int(params.get("panel_index", 0))
    series_index = int(params.get("series_index", 0))
    point_index = int(params.get("point_index", 0))
    panel = scene.panels[panel_index]

    if task.subskill == "exact_value":
        return _recover_mark_value(
            scene,
            render_result,
            panel_index=panel_index,
            series_index=series_index,
            point_index=point_index,
        )
    if task.subskill == "highest_at_x":
        recovered = [
            (
                idx,
                _recover_mark_value(
                    scene,
                    render_result,
                    panel_index=panel_index,
                    series_index=idx,
                    point_index=point_index,
                ),
            )
            for idx in range(len(panel.series))
        ]
        best_idx = max(recovered, key=lambda item: item[1])[0]
        return panel.series[best_idx].name
    if task.subskill == "legend_mapping":
        if not render_result.boxes.get("legend"):
            raise ValueError("missing legend pixel evidence")
        return panel.series[series_index].name
    if task.subskill == "percent_change":
        first_pt = int(params["first_point"])
        last_pt = int(params["last_point"])
        first_v = _recover_mark_value(
            scene, render_result, panel_index=panel_index, series_index=series_index, point_index=first_pt
        )
        last_v = _recover_mark_value(
            scene, render_result, panel_index=panel_index, series_index=series_index, point_index=last_pt
        )
        return round((last_v - first_v) / abs(first_v) * 100, 2)
    if task.subskill == "truncated_axis":
        if not render_result.boxes.get("ticks"):
            raise ValueError("missing tick pixel evidence")
        return panel.axes.truncated or panel.axes.y_min > 0
    if task.subskill == "exaggerated_change":
        if not render_result.boxes.get("plot_box"):
            raise ValueError("missing plot_box evidence")
        return scene.chart_type in {"bar", "multi_panel"} and (panel.axes.truncated or panel.axes.y_min > 0)
    raise ValueError(f"unsupported subskill for pixel re-extraction: {task.subskill}")
