import { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  XAxis,
  YAxis,
} from "recharts";
import type { EvalEntry, ResultsResponse } from "../api/types";
import { Badge, ChartTooltip, DataTable, EmptyState, IllustrativeDemoNotice, SegmentedControl, Tooltip } from "../components/ui";
import { DEMO_DATA_LABEL, DEMO_POLICY_RESULTS, DEMO_RESULTS, DEMO_EVALUATORS } from "../data/demoAnalytics";

const SKILLS = ["reading", "comparison", "relational", "multi_step", "trap_detection", "robustness"];
const KNOBS = ["noise", "clutter", "color_similarity", "resolution", "series_count"] as const;
const SERIES_COLORS = ["#3FB6A8", "#F2A33A", "#D9553F", "#9AA3AF", "#EDE8DF"];

export function ResultsPage({ results }: { results: ResultsResponse }) {
  const [selectedKnob, setSelectedKnob] = useState<(typeof KNOBS)[number]>("noise");
  const usesDemoPolicies = results.policies.length === 0;
  const policies = usesDemoPolicies ? DEMO_POLICY_RESULTS : results.policies;
  const allEntries: EvalEntry[] = [...results.models, ...policies];
  const displayName = (name: string) => DEMO_EVALUATORS[name] ?? name;

  // Build Recharts data points across knob levels.
  const curveFor = (name: string) => results.degradation_curves[name] ?? DEMO_RESULTS.degradation_curves[name];
  const firstCurve = allEntries.length > 0 ? curveFor(allEntries[0].name)?.[selectedKnob] : undefined;
  const knobLevels = firstCurve ? Object.keys(firstCurve) : [];
  const curveData = knobLevels.map((lvl) => {
    const point: Record<string, string | number> = { level: lvl };
    for (const entry of allEntries) {
      const stat = curveFor(entry.name)?.[selectedKnob]?.[lvl];
      if (stat) point[entry.name] = Number((stat.accuracy * 100).toFixed(1));
    }
    return point;
  });

  const breakpointRows = allEntries.map((entry) => ({
    name: displayName(entry.name),
    kind: entry.kind,
    accuracy: `${(entry.accuracy * 100).toFixed(1)}%`,
    ...(results.breakpoints[entry.name] ?? DEMO_RESULTS.breakpoints[entry.name] ?? {}),
  }));
  const overallData = allEntries.map((entry) => ({
    name: displayName(entry.name),
    accuracy: Number((entry.accuracy * 100).toFixed(1)),
    severity_weighted: Number((entry.severity_weighted_accuracy * 100).toFixed(1)),
  }));

  return (
    <div className="space-y-8 vtf-enter">
      <header>
        <h1 className="font-serif text-3xl sm:text-4xl">Evaluation Results</h1>
        <p className="text-sm text-muted mt-1">{usesDemoPolicies ? DEMO_DATA_LABEL : results.note}</p>
      </header>

      {usesDemoPolicies && <IllustrativeDemoNotice />}

      {results.models.length === 0 && (
        <EmptyState
          title="No real frontier models have been run yet"
          description="No real frontier-model runs are present. The reference-policy values shown on this page are illustrative synthetic baselines, not live model results. To run a local benchmark, configure a provider key and use: vtf bench --models openai:gpt-4o-mini --max-spend-usd 2.00"
        />
      )}

      <section className="space-y-3">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <h2 className="font-serif text-2xl">Skill × Policy/Model Heatmap (Hover for 95% Wilson CI)</h2>
        </div>
        <div className="overflow-x-auto rounded-md border border-hairline bg-surface">
          <table className="w-full text-sm border-collapse">
            <thead>
              <tr className="border-b border-hairline bg-surface-quiet text-[11px] uppercase tracking-wider text-muted">
                <th className="px-4 py-3 text-left">Evaluator</th>
                <th className="px-4 py-3 text-left">Type</th>
                <th className="px-4 py-3 text-right">Overall</th>
                {SKILLS.map((skill) => (
                  <th key={skill} className="px-3 py-3 text-right">
                    {skill.replace("_", " ")}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline-subtle">
              {allEntries.map((entry) => (
                <tr key={entry.name} className="hover:bg-surface-elevated/40">
                  <td className="px-4 py-3 font-mono text-xs text-ink">{displayName(entry.name)}</td>
                  <td className="px-4 py-3">
                    <Badge tone={entry.kind === "model" ? "model" : "policy"}>
                      {entry.kind === "model" ? "frontier model" : "reference policy"}
                    </Badge>
                  </td>
                  <td className="px-4 py-3 text-right font-mono">
                    <Tooltip
                      content={`${entry.correct}/${entry.total} · 95% CI [${(entry.ci_low * 100).toFixed(1)}%, ${(entry.ci_high * 100).toFixed(1)}%]`}
                    >
                      <span className="cursor-help underline decoration-dotted">
                        {(entry.accuracy * 100).toFixed(1)}%
                      </span>
                    </Tooltip>
                  </td>
                  {SKILLS.map((skill) => {
                    const cell = entry.by_skill[skill];
                    if (!cell) {
                      return (
                        <td key={skill} className="px-3 py-3 text-right font-mono text-muted">
                          —
                        </td>
                      );
                    }
                    const pct = cell.accuracy * 100;
                    const bg =
                      pct >= 80
                        ? "bg-correct-soft text-correct"
                        : pct >= 50
                          ? "bg-accent-soft text-accent"
                          : "bg-wrong-soft text-wrong";
                    return (
                      <td key={skill} className="px-2 py-2 text-right">
                        <Tooltip
                          content={`${cell.correct}/${cell.total} · Wilson 95% CI [${(cell.ci_low * 100).toFixed(1)}%, ${(cell.ci_high * 100).toFixed(1)}%]`}
                        >
                          <span className={`inline-block px-2.5 py-1 rounded-sm font-mono text-xs cursor-help ${bg}`}>
                            {pct.toFixed(0)}%
                          </span>
                        </Tooltip>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="font-serif text-2xl">Overall Evaluator Performance</h2>
        <div className="p-5 rounded-md bg-surface border border-hairline-subtle h-80">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={overallData} margin={{ top: 8, right: 20, left: 2, bottom: 8 }}>
              <CartesianGrid stroke="var(--vtf-hairline-subtle)" strokeDasharray="3 3" />
              <XAxis dataKey="name" stroke="var(--vtf-muted)" tick={{ fontSize: 11, fontFamily: "JetBrains Mono" }} />
              <YAxis domain={[0, 100]} unit="%" stroke="var(--vtf-muted)" tick={{ fontSize: 12, fontFamily: "JetBrains Mono" }} />
              <ChartTooltip />
              <Legend wrapperStyle={{ fontFamily: "JetBrains Mono", fontSize: "11px" }} />
              <Bar dataKey="accuracy" name="Accuracy (%)" fill="#3FB6A8" radius={[6, 6, 0, 0]} />
              <Bar dataKey="severity_weighted" name="Severity-Weighted (%)" fill="#F2A33A" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <h2 className="font-serif text-2xl">Difficulty Degradation Curves</h2>
          <SegmentedControl
            ariaLabel="Difficulty knob selector"
            value={selectedKnob}
            onChange={setSelectedKnob}
            size="sm"
            options={KNOBS.map((k) => ({ value: k, label: k.replace("_", " ") }))}
          />
        </div>
        <div className="p-5 rounded-md bg-surface border border-hairline-subtle h-80">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={curveData} margin={{ top: 10, right: 24, left: 4, bottom: 8 }}>
              <CartesianGrid stroke="var(--vtf-hairline-subtle)" strokeDasharray="3 3" />
              <XAxis
                dataKey="level"
                padding={{ left: 24, right: 24 }}
                stroke="var(--vtf-muted)"
                tick={{ fontSize: 12, fontFamily: "JetBrains Mono" }}
              />
              <YAxis domain={[0, 100]} unit="%" stroke="var(--vtf-muted)" tick={{ fontSize: 12, fontFamily: "JetBrains Mono" }} />
              <ChartTooltip />
              <Legend wrapperStyle={{ fontFamily: "JetBrains Mono", fontSize: "12px" }} />
              {allEntries.map((entry, idx) => (
                <Line
                  key={entry.name}
                  type="monotone"
                  dataKey={entry.name}
                  name={displayName(entry.name)}
                  stroke={SERIES_COLORS[idx % SERIES_COLORS.length]}
                  strokeWidth={2.2}
                  strokeDasharray={entry.kind === "policy" && entry.name === "chance" ? "5 4" : undefined}
                  dot={{ r: 4 }}
                  animationDuration={220}
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="font-serif text-2xl">Break-Points (&lt; 50% Accuracy Threshold)</h2>
        <DataTable
          columns={[
            { key: "name", header: "Evaluator", render: (r) => <span className="font-mono text-xs">{r.name}</span> },
            {
              key: "kind",
              header: "Type",
              render: (r) => (
                <Badge tone={r.kind === "model" ? "model" : "policy"}>
                  {r.kind === "model" ? "model" : "reference policy"}
                </Badge>
              ),
            },
            { key: "accuracy", header: "Overall", align: "right", render: (r) => r.accuracy },
            ...KNOBS.map((k) => ({
              key: k,
              header: k.replace("_", " "),
              align: "right" as const,
              render: (r: Record<string, unknown>) => {
                const bp = r[k] as string | null | undefined;
                return bp ? <Badge tone="wrong">{bp}</Badge> : <span className="text-muted">none</span>;
              },
            })),
          ]}
          rows={breakpointRows}
          rowKey={(r) => r.name}
        />
      </section>
    </div>
  );
}
