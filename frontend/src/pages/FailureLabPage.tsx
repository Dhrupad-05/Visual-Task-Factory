import { useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  XAxis,
  YAxis,
} from "recharts";
import { apiClient } from "../api/client";
import type { FailuresResponse } from "../api/types";
import { Badge, ChartTooltip, CodeAnswer, IllustrativeDemoNotice, Stat } from "../components/ui";
import { DEMO_DATA_LABEL, DEMO_EVALUATORS, DEMO_FAILURES } from "../data/demoAnalytics";

const LABEL_COLORS: Record<string, string> = {
  log_read_as_linear: "#F2A33A",
  dual_axis_confusion: "#D9553F",
  stacked_cumulative_confusion: "#E07D4F",
  truncated_baseline_ignored: "#3FB6A8",
  wrong_series: "#7A8E9E",
  wrong_panel: "#9AA3AF",
  comparison_reversal: "#D9553F",
  distractor_confusion: "#9A6DD7",
  multi_step_failure: "#E07D4F",
  other: "#4E5866",
};

export function FailureLabPage({ failures }: { failures: FailuresResponse }) {
  const usesDemoFailures = Object.keys(failures.by_model).length === 0 && failures.examples.length === 0;
  const displayed = usesDemoFailures ? DEMO_FAILURES : failures;
  const [selectedModel, setSelectedModel] = useState<string>("all");
  const modelEntries = Object.entries(displayed.by_model);
  const displayName = (name: string) => DEMO_EVALUATORS[name] ?? name;

  const allLabels = useMemo(() => {
    const keys = new Set<string>();
    for (const [, info] of modelEntries) for (const key of Object.keys(info.counts)) keys.add(key);
    return Array.from(keys);
  }, [displayed]);
  const chartData = modelEntries.map(([name, info]) => ({ name: displayName(name), ...info.counts }));
  const filteredExamples = displayed.examples.filter((example) => selectedModel === "all" || example.model === selectedModel);
  const avgCoverage = modelEntries.filter(([, info]) => info.wrong_total > 0).reduce(
    (sum, [, info], _, rows) => sum + info.explained_rate / Math.max(1, rows.length), 0,
  );

  return (
    <div className="space-y-8 vtf-enter">
      <header>
        <h1 className="font-serif text-3xl sm:text-4xl">Failure Lab</h1>
        <p className="text-sm text-muted mt-1">
          Misconception classification breakdown, explained vs. uncategorized coverage, and collision rates.
        </p>
      </header>
      {usesDemoFailures && <IllustrativeDemoNotice>{DEMO_DATA_LABEL}</IllustrativeDemoNotice>}

      <section className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <Stat label="Mean Explained Coverage" value={Number((avgCoverage * 100).toFixed(1))} unit="%" decimals={1} tone="accent" hint="Wrong answers matched to a specific misconception" />
        <Stat label="Distractor Collision Rate" value={Number((displayed.collision_rate * 100).toFixed(2))} unit="%" decimals={2} hint="Candidates dropped due to truth/sibling tolerance overlap" />
        <Stat label="Logged Failure Examples" value={displayed.examples.length} hint="Auditable prediction records" />
      </section>

      <section className="space-y-3">
        <h2 className="font-serif text-2xl">Misconception Breakdown by Evaluator</h2>
        <div className="p-5 rounded-md bg-surface border border-hairline-subtle h-80">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData}>
              <CartesianGrid stroke="var(--vtf-hairline-subtle)" strokeDasharray="3 3" />
              <XAxis dataKey="name" stroke="var(--vtf-muted)" tick={{ fontSize: 12, fontFamily: "JetBrains Mono" }} />
              <YAxis stroke="var(--vtf-muted)" tick={{ fontSize: 12, fontFamily: "JetBrains Mono" }} />
              <ChartTooltip />
              <Legend wrapperStyle={{ fontFamily: "JetBrains Mono", fontSize: "11px" }} />
              {allLabels.map((label) => <Bar key={label} dataKey={label} stackId="err" fill={LABEL_COLORS[label] ?? "#6B7480"} />)}
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-serif text-2xl">Failure Examples Gallery</h2>
          <select aria-label="Filter failure examples by evaluator" value={selectedModel} onChange={(event) => setSelectedModel(event.target.value)} className="bg-surface-quiet border border-hairline rounded-sm px-3 py-1.5 text-xs font-mono text-ink">
            <option value="all">All evaluators</option>
            {modelEntries.map(([name]) => <option key={name} value={name}>{displayName(name)}</option>)}
          </select>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {filteredExamples.slice(0, 18).map((example, index) => (
            <article key={`${example.model}-${example.task_id}-${index}`} className="p-4 rounded-md bg-surface border border-hairline-subtle space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <Badge tone={example.kind === "model" ? "model" : "policy"}>{displayName(example.model)}</Badge>
                  <Badge tone={example.classification === "other" ? "neutral" : "wrong"}>{example.classification.replace(/_/g, " ")}</Badge>
                </div>
                <span className="font-mono text-[11px] text-muted">{example.task_id}</span>
              </div>
              <div className="bg-white rounded-sm p-1.5"><img src={apiClient.resolveImageUrl(example.image_url)} alt={example.question} className="w-full h-36 object-contain" loading="lazy" /></div>
              <p className="text-sm text-ink">{example.question}</p>
              <div className="flex flex-wrap gap-2">
                <CodeAnswer label="Truth" value={example.reference_answer} tone="correct" />
                <CodeAnswer label="Predicted" value={example.parsed ?? example.raw_text} tone="wrong" />
                {example.matched_distractor !== undefined && <CodeAnswer label="Distractor" value={example.matched_distractor} tone="accent" />}
              </div>
              {"explanation" in example && <p className="text-xs text-muted leading-relaxed">{String(example.explanation)}</p>}
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}
