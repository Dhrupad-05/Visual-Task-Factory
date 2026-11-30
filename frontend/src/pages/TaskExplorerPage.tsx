import { useEffect, useState } from "react";
import { Eye, Layers, Search, X } from "lucide-react";
import { apiClient } from "../api/client";
import type { PixelBoxRecord, TaskFilters, TaskRecord } from "../api/types";
import { Badge, CodeAnswer, EmptyState, GlassPanel, SegmentedControl, Skeleton } from "../components/ui";

const SKILLS = ["", "reading", "comparison", "relational", "multi_step", "trap_detection", "robustness"];
const CHARTS = ["", "bar", "line", "scatter", "dual_axis", "stacked", "multi_panel"];
const AXES = ["", "linear", "log", "truncated", "dual_axis"];
const DIFFICULTIES = ["", "easy", "medium", "hard"];

const OVERLAY_COLORS: Record<string, string> = {
  plot_box: "#F2A33A",
  marks: "#3FB6A8",
  legend_box: "#D9553F",
  ticks: "#9AA3AF",
};

function resolutionDims(resolution: unknown): { w: number; h: number } {
  if (resolution === "medium") return { w: 640, h: 480 };
  if (resolution === "low") return { w: 480, h: 360 };
  return { w: 800, h: 600 };
}

export function TaskExplorerPage() {
  const [filters, setFilters] = useState<TaskFilters>({ status: "kept", limit: 48 });
  const [tasks, setTasks] = useState<TaskRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<TaskRecord | null>(null);
  const [showOverlay, setShowOverlay] = useState(true);
  const [activeGroups, setActiveGroups] = useState<Record<string, boolean>>({
    plot_box: true,
    marks: true,
    legend_box: true,
    ticks: false,
  });

  useEffect(() => {
    let active = true;
    setLoading(true);
    apiClient
      .getTasks(filters)
      .then((res) => {
        if (!active) return;
        setTasks(res.items);
        setTotal(res.total);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [filters]);

  const selectCls =
    "bg-surface-quiet border border-hairline rounded-sm px-3 py-1.5 text-xs text-ink font-sans";

  const dims = resolutionDims(selected?.difficulty?.resolution);
  const boxes = selected?.evidence_boxes ?? {};
  const sceneSpec = selected?.scene_spec as
    | {
        chart_type?: string;
        panels?: Array<{
          axes?: Record<string, unknown>;
          series?: Array<{ name: string; axis?: string; values: number[]; color: string }>;
        }>;
      }
    | undefined;
  const panelIdx = Number(selected?.difficulty?.panel_index ?? 0);
  const seriesIdx = Number(selected?.difficulty?.series_index ?? 0);
  const pointIdx = Number(selected?.difficulty?.point_index ?? 0);
  const targetPanel = sceneSpec?.panels?.[panelIdx];
  const targetSeries = targetPanel?.series?.[seriesIdx];

  return (
    <div className="space-y-6 vtf-enter">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-3xl sm:text-4xl">Task Explorer</h1>
          <p className="text-sm text-muted mt-1">
            Inspect spec-derived tasks, distractors, and pixel evidence boxes ({total} matching).
          </p>
        </div>
        <SegmentedControl
          ariaLabel="Task status filter"
          value={(filters.status as "kept" | "rejected" | "all") ?? "kept"}
          onChange={(status) => setFilters((f) => ({ ...f, status }))}
          size="sm"
          options={[
            { value: "kept", label: "Kept" },
            { value: "rejected", label: "Rejected" },
            { value: "all", label: "All" },
          ]}
        />
      </header>

      <GlassPanel radius="md" className="p-4 flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="w-4 h-4 text-muted absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="search"
            value={filters.search ?? ""}
            onChange={(e) => setFilters((f) => ({ ...f, search: e.target.value || undefined }))}
            placeholder="Search question or task_id..."
            aria-label="Search tasks"
            className="w-full bg-surface-quiet border border-hairline rounded-sm pl-9 pr-3 py-1.5 text-xs text-ink placeholder:text-muted"
          />
        </div>
        <select
          aria-label="Filter by skill"
          value={filters.skill ?? ""}
          onChange={(e) => setFilters((f) => ({ ...f, skill: e.target.value || undefined }))}
          className={selectCls}
        >
          <option value="">All skills</option>
          {SKILLS.filter(Boolean).map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
        <select
          aria-label="Filter by difficulty"
          value={filters.difficulty ?? ""}
          onChange={(e) => setFilters((f) => ({ ...f, difficulty: e.target.value || undefined }))}
          className={selectCls}
        >
          <option value="">All difficulties</option>
          {DIFFICULTIES.filter(Boolean).map((d) => (
            <option key={d} value={d}>
              {d}
            </option>
          ))}
        </select>
        <select
          aria-label="Filter by chart type"
          value={filters.chart_type ?? ""}
          onChange={(e) => setFilters((f) => ({ ...f, chart_type: e.target.value || undefined }))}
          className={selectCls}
        >
          <option value="">All charts</option>
          {CHARTS.filter(Boolean).map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
        <select
          aria-label="Filter by axis type"
          value={filters.axis_type ?? ""}
          onChange={(e) => setFilters((f) => ({ ...f, axis_type: e.target.value || undefined }))}
          className={selectCls}
        >
          <option value="">All axes</option>
          {AXES.filter(Boolean).map((a) => (
            <option key={a} value={a}>
              {a}
            </option>
          ))}
        </select>
      </GlassPanel>

      {loading ? (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {Array.from({ length: 6 }).map((_, idx) => (
            <Skeleton key={idx} className="h-64" />
          ))}
        </div>
      ) : tasks.length === 0 ? (
        <EmptyState
          title="No tasks match these filters"
          description="Relax one of the filter dimensions or switch status to All."
        />
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {tasks.map((task) => (
            <button
              key={task.task_id}
              type="button"
              data-testid="task-card"
              onClick={() => setSelected(task)}
              className="text-left p-4 rounded-md bg-surface border border-hairline-subtle hover:border-accent/50 transition-all duration-fast ease-spring flex flex-col justify-between gap-3"
            >
              <div>
                <div className="bg-white rounded-sm p-1.5 mb-3">
                  <img
                    src={apiClient.resolveImageUrl(task.image_url)}
                    alt={task.question}
                    className="w-full h-40 object-contain"
                    loading="lazy"
                  />
                </div>
                <div className="flex flex-wrap gap-1.5 mb-2">
                  <Badge tone="accent">{task.skill}</Badge>
                  <Badge tone="neutral">{String(task.chart_type ?? task.difficulty?.chart_type ?? "")}</Badge>
                  <Badge tone="neutral">{String(task.difficulty_level ?? task.difficulty?.level ?? "")}</Badge>
                  {task.status === "rejected" && <Badge tone="wrong">rejected</Badge>}
                </div>
                <p className="text-sm text-ink leading-snug">{task.question}</p>
              </div>
              <div className="flex items-center justify-between pt-2 border-t border-hairline-subtle text-xs text-muted font-mono">
                <span>{task.task_id}</span>
                <span>ref: {String(task.reference_answer)}</span>
              </div>
            </button>
          ))}
        </div>
      )}

      {selected && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`Task detail ${selected.task_id}`}
          className="fixed inset-0 z-50 bg-black/65 flex justify-end"
          onClick={() => setSelected(null)}
        >
          <GlassPanel
            strong
            radius="lg"
            className="w-full max-w-2xl h-full overflow-y-auto p-6 space-y-6 rounded-r-none"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-4">
              <div>
                <div className="flex flex-wrap gap-1.5 mb-2">
                  <Badge tone="accent">{selected.skill}</Badge>
                  <Badge tone="neutral">{selected.subskill}</Badge>
                  <Badge tone={selected.status === "rejected" ? "wrong" : "correct"}>
                    {selected.status ?? "kept"}
                  </Badge>
                </div>
                <h2 className="font-serif text-2xl">{selected.question}</h2>
                <div className="font-mono text-xs text-muted mt-1">{selected.task_id}</div>
              </div>
              <button
                type="button"
                aria-label="Close detail drawer"
                onClick={() => setSelected(null)}
                className="p-2 rounded-sm border border-hairline text-muted hover:text-ink"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <button
                  type="button"
                  onClick={() => setShowOverlay((v) => !v)}
                  className="inline-flex items-center gap-1.5 px-3 py-1 rounded-sm border border-hairline text-xs font-mono hover:border-accent"
                >
                  <Layers className="w-3.5 h-3.5 text-accent" />
                  {showOverlay ? "Hide Pixel Boxes" : "Show Pixel Boxes"}
                </button>
                {showOverlay && (
                  <div className="flex flex-wrap gap-2">
                    {Object.keys(OVERLAY_COLORS).map((grp) => (
                      <button
                        key={grp}
                        type="button"
                        onClick={() => setActiveGroups((g) => ({ ...g, [grp]: !g[grp] }))}
                        className={`px-2 py-0.5 rounded-sm border text-[11px] font-mono ${
                          activeGroups[grp] ? "border-hairline text-ink" : "border-transparent text-muted opacity-50"
                        }`}
                      >
                        <span
                          className="inline-block w-2 h-2 rounded-full mr-1"
                          style={{ backgroundColor: OVERLAY_COLORS[grp] }}
                        />
                        {grp}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <div className="relative bg-white rounded-md overflow-hidden border border-hairline">
                <img
                  src={apiClient.resolveImageUrl(selected.image_url)}
                  alt={selected.question}
                  className="w-full h-auto block"
                />
                {showOverlay && Object.keys(boxes).length > 0 && (
                  <svg
                    viewBox={`0 0 ${dims.w} ${dims.h}`}
                    className="absolute inset-0 w-full h-full pointer-events-none"
                  >
                    {Object.entries(boxes).map(([group, list]) => {
                      if (!activeGroups[group]) return null;
                      const stroke = OVERLAY_COLORS[group] ?? "#F2A33A";
                      return (list as PixelBoxRecord[]).map((b, i) => (
                        <rect
                          key={`${group}-${i}`}
                          x={b.x0}
                          y={b.y0}
                          width={Math.max(1, b.x1 - b.x0)}
                          height={Math.max(1, b.y1 - b.y0)}
                          fill="none"
                          stroke={stroke}
                          strokeWidth={group === "plot_box" ? 2 : 1.5}
                          strokeDasharray={group === "legend_box" ? "4 2" : undefined}
                        />
                      ));
                    })}
                  </svg>
                )}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-4">
              <div className="p-3.5 rounded-sm bg-surface-quiet border border-hairline-subtle space-y-1.5">
                <div className="text-[11px] uppercase tracking-wider text-muted">Reference Answer</div>
                <CodeAnswer value={selected.reference_answer} tone="correct" />
                {selected.tolerance !== null && (
                  <div className="font-mono text-xs text-muted">tolerance: ±{selected.tolerance}</div>
                )}
              </div>
              <div className="p-3.5 rounded-sm bg-surface-quiet border border-hairline-subtle space-y-1.5">
                <div className="text-[11px] uppercase tracking-wider text-muted">Validation</div>
                <div className="font-mono text-xs text-ink">
                  {selected.validation?.passed === false
                    ? `Rejected (${String(selected.validation?.reason ?? "unknown")})`
                    : "Passed all validators"}
                </div>
                <div className="font-mono text-[11px] text-muted">
                  axis={String(selected.axis_type)} · res={String(selected.difficulty?.resolution ?? "high")}
                </div>
              </div>
            </div>

            <div className="p-4 rounded-sm bg-surface-quiet border border-hairline-subtle space-y-2">
              <div className="flex items-center gap-1.5 text-xs uppercase tracking-wider text-muted">
                <Eye className="w-3.5 h-3.5 text-accent" /> How Reference Was Derived (Spec Fields)
              </div>
              {targetPanel ? (
                <div className="font-mono text-xs space-y-1 text-ink">
                  <div>
                    panel[{panelIdx}].axes:{" "}
                    <span className="text-accent">
                      y_type={String(targetPanel.axes?.y_type)}, y_min={String(targetPanel.axes?.y_min)}, y_max=
                      {String(targetPanel.axes?.y_max)}, truncated={String(targetPanel.axes?.truncated)}
                    </span>
                  </div>
                  {targetSeries && (
                    <div>
                      series[{seriesIdx}] ({targetSeries.name}):{" "}
                      <span className="text-correct">
                        values[{pointIdx}] = {String(targetSeries.values[pointIdx])}
                      </span>
                    </div>
                  )}
                </div>
              ) : (
                <pre className="font-mono text-xs text-muted overflow-x-auto">
                  {JSON.stringify(selected.difficulty, null, 2)}
                </pre>
              )}
            </div>

            <div className="space-y-2">
              <div className="text-xs uppercase tracking-wider text-muted">Spec-Derived Distractors</div>
              {Object.keys(selected.distractors ?? {}).length === 0 ? (
                <div className="text-xs text-muted">No non-colliding distractors for this task.</div>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {Object.entries(selected.distractors).map(([name, val]) => (
                    <CodeAnswer key={name} label={name} value={val} tone="accent" />
                  ))}
                </div>
              )}
            </div>
          </GlassPanel>
        </div>
      )}
    </div>
  );
}
