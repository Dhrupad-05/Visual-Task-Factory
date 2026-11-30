import { useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from "recharts";
import { apiClient } from "../api/client";
import type { FailuresResponse } from "../api/types";
import { Badge, CodeAnswer, Stat } from "../components/ui";

const LABEL_COLORS: Record<string, string> = {
  log_read_as_linear: "#F2A33A",
  dual_axis_confusion: "#D9553F",
  stacked_cumulative_confusion: "#E07D4F",
  truncated_baseline_ignored: "#3FB6A8",
  wrong_series: "#7A8E9E",
  wrong_panel: "#9AA3AF",
  other: "#4E5866",
};

export function FailureLabPage({ failures }: { failures: FailuresResponse }) {
  const [selectedModel, setSelectedModel] = useState<string>("all");
  const modelEntries = Object.entries(failures.by_model);

  const allLabels = useMemo(() => {
    const keys = new Set<string>();
    for (const [, info] of modelEntries) {
      for (const k of Object.keys(info.counts)) keys.add(k);
    }
    return Array.from(keys);
  }, [modelEntries]);

  const chartData = modelEntries.map(([name, info]) => ({
    name,
    ...info.counts,
  }));

  const filteredExamples = failures.examples.filter(
    (ex) => selectedModel === "all" || ex.model === selectedModel
  );

  const avgCoverage =
    modelEntries.length > 0
      ? modelEntries
          .filter(([, info]) => info.wrong_total > 0)
          .reduce((acc, [, info], _, arr) => acc + info.explained_rate / Math.max(1, arr.length), 0)
      : 0;

  return (
    <div className="space-y-8 vtf-enter">
      <header>
        <h1 className="font-serif text-3xl sm:text-4xl">Failure Lab</h1>
        <p className="text-sm text-muted mt-1">
          Misconception classification breakdown, explained vs. uncategorized coverage, and collision rates.
        </p>
      </header>

      <section className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <Stat
          label="Mean Explained Coverage"
          value={Number((avgCoverage * 100).toFixed(1))}
          unit="%"
          decimals={1}
          tone="accent"
          hint="Wrong answers matched to a specific misconception"
        />
        <Stat
          label="Distractor Collision Rate"
          value={Number((failures.collision_rate * 100).toFixed(2))}
          unit="%"
          decimals={2}
          hint="Candidates dropped due to truth/sibling tolerance overlap"
        />
        <Stat
          label="Logged Failure Examples"
          value={failures.examples.length}
          hint="Auditable prediction records"
        />
      </section>

      <section className="space-y-3">
        <h2 className="font-serif text-2xl">Misconception Breakdown by Evaluator</h2>
        <div className="p-5 rounded-md bg-surface border border-hairline-subtle h-80">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData}>
              <CartesianGrid stroke="var(--vtf-hairline-subtle)" strokeDasharray="3 3" />
              <XAxis dataKey="name" stroke="var(--vtf-muted)" tick={{ fontSize: 12, fontFamily: "JetBrains Mono" }} />
              <YAxis stroke="var(--vtf-muted)" tick={{ fontSize: 12, fontFamily: "JetBrains Mono" }} />
              <RechartsTooltip
                contentStyle={{
                  backgroundColor: "var(--vtf-surface-elevated)",
                  border: "1px solid var(--vtf-hairline)",
                  borderRadius: "14px",
                  color: "var(--vtf-ink)",
                  fontFamily: "JetBrains Mono",
                  fontSize: "12px",
                }}
              />
              <Legend wrapperStyle={{ fontFamily: "JetBrains Mono", fontSize: "11px" }} />
              {allLabels.map((lbl) => (
                <Bar
                  key={lbl}
                  dataKey={lbl}
                  stackId="err"
                  fill={LABEL_COLORS[lbl] ?? "#6B7480"}
                />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-serif text-2xl">Failure Examples Gallery</h2>
          <select
            aria-label="Filter failure examples by evaluator"
            value={selectedModel}
            onChange={(e) => setSelectedModel(e.target.value)}
            className="bg-surface-quiet border border-hairline rounded-sm px-3 py-1.5 text-xs font-mono text-ink"
          >
            <option value="all">All evaluators</option>
            {modelEntries.map(([name]) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {filteredExamples.slice(0, 18).map((ex, idx) => (
            <article
              key={`${ex.model}-${ex.task_id}-${idx}`}
              className="p-4 rounded-md bg-surface border border-hairline-subtle space-y-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <Badge tone={ex.kind === "model" ? "model" : "policy"}>{ex.model}</Badge>
                  <Badge tone={ex.classification === "other" ? "neutral" : "wrong"}>
                    {ex.classification}
                  </Badge>
                </div>
                <span className="font-mono text-[11px] text-muted">{ex.task_id}</span>
              </div>
              <div className="bg-white rounded-sm p-1.5">
                <img
                  src={apiClient.resolveImageUrl(ex.image_url)}
                  alt={ex.question}
                  className="w-full h-36 object-contain"
                  loading="lazy"
                />
              </div>
              <p className="text-sm text-ink">{ex.question}</p>
              <div className="flex flex-wrap gap-2">
                <CodeAnswer label="Truth" value={ex.reference_answer} tone="correct" />
                <CodeAnswer label="Predicted" value={ex.parsed ?? ex.raw_text} tone="wrong" />
                {ex.matched_distractor !== undefined && (
                  <CodeAnswer label="Distractor" value={ex.matched_distractor} tone="accent" />
                )}
              </div>
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}
