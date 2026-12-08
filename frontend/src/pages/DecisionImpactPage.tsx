import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  XAxis,
  YAxis,
} from "recharts";
import type { ResultsResponse } from "../api/types";
import { Badge, ChartTooltip, DataTable, IllustrativeDemoNotice, Stat } from "../components/ui";
import { DEMO_DATA_LABEL, DEMO_DECISION_CONTEXT, DEMO_EVALUATORS, DEMO_POLICY_RESULTS, DEMO_RESULTS } from "../data/demoAnalytics";

export function DecisionImpactPage({ results }: { results: ResultsResponse }) {
  const usesDemoPolicies = results.policies.length === 0;
  const policies = usesDemoPolicies ? DEMO_POLICY_RESULTS : results.policies;
  const entries = [...results.models, ...policies];
  const chartData = entries.map((entry) => ({
    name: DEMO_EVALUATORS[entry.name] ?? entry.name,
    kind: entry.kind,
    plain_accuracy: Number((entry.accuracy * 100).toFixed(1)),
    severity_weighted: Number((entry.severity_weighted_accuracy * 100).toFixed(1)),
  }));
  const decisionScores = chartData.map((entry) => entry.severity_weighted);
  const meanDecision = decisionScores.length ? decisionScores.reduce((sum, value) => sum + value, 0) / decisionScores.length : 0;
  const meanAccuracy = chartData.length ? chartData.reduce((sum, entry) => sum + entry.plain_accuracy, 0) / chartData.length : 0;
  const weakest = [...chartData].sort((a, b) => a.severity_weighted - b.severity_weighted)[0];
  const gate = DEMO_DECISION_CONTEXT.gatePercent;
  const sensitivity = (results.severity_sensitivity?.length
      ? results.severity_sensitivity.filter((row) => Array.isArray(row.order)).map((row) => ({
          numeric_scale: Number(row.numeric_scale),
          distractor_penalty: Number(row.distractor_penalty),
          order: row.order as string[],
        }))
      : DEMO_RESULTS.severity_sensitivity ?? []) as Array<{ numeric_scale: number; distractor_penalty: number; order: string[] }>;
  const sensitivityRows = sensitivity.map((row, idx) => ({
    id: String(idx), numeric_scale: String(row.numeric_scale), distractor_penalty: String(row.distractor_penalty),
    order: row.order.map((name) => DEMO_EVALUATORS[name] ?? name).join(" > "),
  }));

  return (
    <div className="space-y-8 vtf-enter">
      <header>
        <h1 className="font-serif text-3xl sm:text-4xl">Decision Impact</h1>
        <p className="text-sm text-muted mt-1">Compares unweighted accuracy against severity-weighted decision score across visual traps.</p>
      </header>
      {usesDemoPolicies && <IllustrativeDemoNotice>{DEMO_DATA_LABEL}</IllustrativeDemoNotice>}

      <section className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <Stat label="Mean accuracy" value={Number(meanAccuracy.toFixed(1))} unit="%" decimals={1} hint="Across displayed model and reference-policy rows" />
        <Stat label="Mean decision score" value={Number(meanDecision.toFixed(1))} unit="%" decimals={1} tone="accent" hint="Arithmetic mean of severity-weighted scores shown below" />
        <Stat label={`Below ${gate}% illustrative gate`} value={chartData.filter((row) => row.severity_weighted < gate).length} hint={weakest ? `Lowest displayed score: ${weakest.name} (${weakest.severity_weighted}%)` : "No evaluator data"} />
      </section>

      <div className="p-5 rounded-md bg-surface border border-hairline-subtle space-y-2">
        <div className="text-xs uppercase tracking-wider text-muted">Severity Scoring Formula</div>
        <pre className="font-mono text-xs sm:text-sm text-ink overflow-x-auto leading-relaxed">{`severity(correct)              = 0.0
severity(numeric wrong)        = min(1.0, numeric_scale * |pred - truth| / |truth|)
severity(distractor trap hit)  = distractor_penalty   (default 1.5)
severity(other wrong)          = 1.0
decision_weighted_accuracy     = 1.0 - mean(severity)`}</pre>
      </div>

      <section className="space-y-3">
        <h2 className="font-serif text-2xl">Plain Accuracy vs. Severity-Weighted Score</h2>
        <div className="p-5 rounded-md bg-surface border border-hairline-subtle h-80">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData}>
              <CartesianGrid stroke="var(--vtf-hairline-subtle)" strokeDasharray="3 3" />
              <XAxis dataKey="name" stroke="var(--vtf-muted)" tick={{ fontSize: 12, fontFamily: "JetBrains Mono" }} />
              <YAxis domain={[0, 100]} unit="%" stroke="var(--vtf-muted)" tick={{ fontSize: 12, fontFamily: "JetBrains Mono" }} />
              <ChartTooltip />
              <Legend wrapperStyle={{ fontFamily: "JetBrains Mono", fontSize: "12px" }} />
              <Bar dataKey="plain_accuracy" name="Plain Accuracy (%)" fill="#9AA3AF" radius={[6, 6, 0, 0]} />
              <Bar dataKey="severity_weighted" name="Severity-Weighted (%)" fill="#F2A33A" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
        <DataTable
          columns={[
            { key: "name", header: "Evaluator", render: (row) => <span className="font-mono text-xs">{row.name}</span> },
            { key: "kind", header: "Type", render: (row) => <Badge tone={row.kind === "model" ? "model" : "policy"}>{row.kind === "model" ? "frontier model" : "reference policy"}</Badge> },
            { key: "plain_accuracy", header: "Plain accuracy", align: "right", render: (row) => `${row.plain_accuracy}%` },
            { key: "severity_weighted", header: "Decision score", align: "right", render: (row) => `${row.severity_weighted}%` },
            { key: "gate", header: `Illustrative ${gate}% gate`, align: "right", render: (row) => <Badge tone={row.severity_weighted >= gate ? "correct" : "wrong"}>{row.severity_weighted >= gate ? "meets" : "below"}</Badge> },
          ]}
          rows={chartData}
          rowKey={(row) => row.name}
        />
        <p className="text-xs text-muted">The {gate}% release gate is a demonstration threshold, not a product certification or domain-specific safety standard.</p>
      </section>

      <section className="space-y-3">
        <h2 className="font-serif text-2xl">Hypothetical Decision Contexts</h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {DEMO_DECISION_CONTEXT.scenarios.map((item) => (
            <div key={item.domain} className="p-5 rounded-md bg-surface border border-hairline-subtle space-y-2.5">
              <div className="flex items-center justify-between"><h3 className="font-serif text-xl">{item.domain}</h3><Badge tone="wrong">{item.trap}</Badge></div>
              <p className="text-sm text-muted leading-relaxed">{item.explanation}</p>
            </div>
          ))}
        </div>
      </section>

      {sensitivityRows.length > 0 && <section className="space-y-3">
        <h2 className="font-serif text-2xl">Ranking Stability Across Severity Constants</h2>
        <DataTable
          columns={[
            { key: "numeric_scale", header: "numeric_scale", align: "right", render: (row) => row.numeric_scale },
            { key: "distractor_penalty", header: "distractor_penalty", align: "right", render: (row) => row.distractor_penalty },
            { key: "order", header: "Induced Model/Policy Ranking", render: (row) => <span className="font-mono text-xs">{row.order}</span> },
          ]}
          rows={sensitivityRows}
          rowKey={(row) => row.id}
        />
      </section>}
    </div>
  );
}
