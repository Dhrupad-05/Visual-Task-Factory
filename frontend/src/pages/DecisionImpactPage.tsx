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
import type { ResultsResponse } from "../api/types";
import { Badge, DataTable } from "../components/ui";

const DOMAIN_EXAMPLES = [
  {
    domain: "Finance",
    trap: "log_read_as_linear",
    consequence:
      "Reading a logarithmic revenue chart as linear turns an exponential 10× risk surge at midpoint into a moderate 50% estimate, under-sizing capital reserves.",
  },
  {
    domain: "Healthcare",
    trap: "truncated_baseline_ignored",
    consequence:
      "Ignoring a truncated baseline (e.g. y_min=70 instead of 0) makes a 4% adverse-event rate shift appear as a 300% spike, triggering misallocated triage.",
  },
  {
    domain: "Operations",
    trap: "dual_axis_confusion",
    consequence:
      "Reading a right-axis latency series against the left-axis error-rate scale misstates SLA breach magnitude by an order of magnitude.",
  },
];

export function DecisionImpactPage({ results }: { results: ResultsResponse }) {
  const allEntries = [...results.models, ...results.policies];
  const chartData = allEntries.map((entry) => ({
    name: entry.name,
    plain_accuracy: Number((entry.accuracy * 100).toFixed(1)),
    severity_weighted: Number((entry.severity_weighted_accuracy * 100).toFixed(1)),
  }));

  const sensitivityRows = (results.severity_sensitivity ?? []).map((row, idx) => ({
    id: String(idx),
    numeric_scale: String(row.numeric_scale),
    distractor_penalty: String(row.distractor_penalty),
    order: Array.isArray(row.order) ? row.order.join(" > ") : "",
  }));

  return (
    <div className="space-y-8 vtf-enter">
      <header>
        <h1 className="font-serif text-3xl sm:text-4xl">Decision Impact</h1>
        <p className="text-sm text-muted mt-1">
          Compares unweighted accuracy against severity-weighted decision score across visual traps.
        </p>
      </header>

      <div className="p-5 rounded-md bg-surface border border-hairline-subtle space-y-2">
        <div className="text-xs uppercase tracking-wider text-muted">Severity Scoring Formula</div>
        <pre className="font-mono text-xs sm:text-sm text-ink overflow-x-auto leading-relaxed">
{`severity(correct)              = 0.0
severity(numeric wrong)        = min(1.0, numeric_scale * |pred - truth| / |truth|)
severity(distractor trap hit)  = distractor_penalty   (default 1.5)
severity(other wrong)          = 1.0
decision_weighted_accuracy     = 1.0 - mean(severity)`}
        </pre>
      </div>

      <section className="space-y-3">
        <h2 className="font-serif text-2xl">Plain Accuracy vs. Severity-Weighted Score</h2>
        <div className="p-5 rounded-md bg-surface border border-hairline-subtle h-80">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData}>
              <CartesianGrid stroke="var(--vtf-hairline-subtle)" strokeDasharray="3 3" />
              <XAxis dataKey="name" stroke="var(--vtf-muted)" tick={{ fontSize: 12, fontFamily: "JetBrains Mono" }} />
              <YAxis domain={[0, 100]} unit="%" stroke="var(--vtf-muted)" tick={{ fontSize: 12, fontFamily: "JetBrains Mono" }} />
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
              <Legend wrapperStyle={{ fontFamily: "JetBrains Mono", fontSize: "12px" }} />
              <Bar dataKey="plain_accuracy" name="Plain Accuracy (%)" fill="#9AA3AF" radius={[6, 6, 0, 0]} />
              <Bar dataKey="severity_weighted" name="Severity-Weighted (%)" fill="#F2A33A" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="font-serif text-2xl">Why Chart Errors Matter</h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {DOMAIN_EXAMPLES.map((item) => (
            <div
              key={item.domain}
              className="p-5 rounded-md bg-surface border border-hairline-subtle space-y-2.5"
            >
              <div className="flex items-center justify-between">
                <h3 className="font-serif text-xl">{item.domain}</h3>
                <Badge tone="wrong">{item.trap}</Badge>
              </div>
              <p className="text-sm text-muted leading-relaxed">{item.consequence}</p>
            </div>
          ))}
        </div>
      </section>

      {sensitivityRows.length > 0 && (
        <section className="space-y-3">
          <h2 className="font-serif text-2xl">Ranking Stability Across Severity Constants</h2>
          <DataTable
            columns={[
              { key: "numeric_scale", header: "numeric_scale", align: "right", render: (r) => r.numeric_scale },
              { key: "distractor_penalty", header: "distractor_penalty", align: "right", render: (r) => r.distractor_penalty },
              { key: "order", header: "Induced Model/Policy Ranking", render: (r) => <span className="font-mono text-xs">{r.order}</span> },
            ]}
            rows={sensitivityRows}
            rowKey={(r) => r.id}
          />
        </section>
      )}
    </div>
  );
}
