import { ArrowRight } from "lucide-react";
import type { FailuresResponse, ResultsResponse, SummaryResponse, ValidationResponse } from "../api/types";
import { Badge, DataTable, GlassPanel, Stat } from "../components/ui";

export interface OverviewPageProps {
  summary: SummaryResponse;
  validation: ValidationResponse;
  results: ResultsResponse;
  failures: FailuresResponse;
  onNavigate: (page: string) => void;
}

export function OverviewPage({
  summary,
  validation,
  results,
  failures,
  onNavigate,
}: OverviewPageProps) {
  const uniqueScenes = Math.max(
    1,
    Object.values(summary.chart_counts).reduce((acc, n) => acc + n, 0) / 6
  );
  const pipelineStages = [
    { name: "Spec", detail: "Seeded JSON scenes", count: `${Math.round(uniqueScenes)} scenes` },
    { name: "Render", detail: "Agg + pixel boxes", count: `${Math.round(uniqueScenes)} PNGs` },
    { name: "Question", detail: "6-skill templates", count: `${summary.generated} tasks` },
    { name: "Answer", detail: "Pure spec truth", count: `${summary.generated} refs` },
    { name: "Validate", detail: "Pixel + necessity", count: `${summary.kept} kept` },
    { name: "Evaluate", detail: "Cached + capped", count: `${results.policies.length}p / ${results.models.length}m` },
    { name: "Analyze", detail: "Failure + impact", count: `${failures.examples.length} examples` },
  ];

  const gridRows = Object.entries(summary.difficulty_grid).map(([skill, counts]) => ({
    skill,
    easy: counts.easy ?? 0,
    medium: counts.medium ?? 0,
    hard: counts.hard ?? 0,
    total: (counts.easy ?? 0) + (counts.medium ?? 0) + (counts.hard ?? 0),
  }));

  return (
    <div className="space-y-10 vtf-enter">
      <section className="max-w-4xl space-y-4">
        <Badge tone="accent">Chart Forensics · Track 2</Badge>
        <h1 className="font-serif text-4xl sm:text-5xl lg:text-6xl leading-[1.05] tracking-tight text-ink">
          Multimodal chart failures trace to visual illusions—not random noise.
        </h1>
        <p className="text-base sm:text-lg text-muted leading-relaxed max-w-3xl">
          Visual Task Factory synthesizes deterministic charts whose reference answers, misconception
          distractors, and controlled minimal pairs come exclusively from the scene specification—then
          verifies every rendered image back through pixel geometry before scoring models.
        </p>
      </section>

      <section className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <Stat
          label="Tasks Kept"
          value={summary.kept}
          hint={`${summary.generated} generated · ${summary.rejected} rejected`}
          tone="correct"
        />
        <Stat
          label="Rejection Rate"
          value={Number((summary.rejection_rate * 100).toFixed(2))}
          unit="%"
          decimals={2}
          hint="Gate threshold < 25%"
          tone={summary.rejection_rate < 0.25 ? "default" : "wrong"}
        />
        <Stat
          label="Re-extraction Agreement"
          value={
            summary.reextraction_agreement !== null
              ? Number((summary.reextraction_agreement * 100).toFixed(1))
              : 0
          }
          unit="%"
          decimals={1}
          hint={`${validation.reextraction.checked ?? summary.kept} tasks verified from PNG`}
          tone="accent"
        />
        <Stat
          label="Models / Policies Run"
          value={`${results.models.length} / ${results.policies.length}`}
          hint={
            results.models.length === 0
              ? "No API keys run; reference policies only"
              : "Frontier models + reference policies"
          }
        />
      </section>

      <section className="space-y-4">
        <div className="flex items-baseline justify-between gap-4 flex-wrap">
          <h2 className="font-serif text-2xl sm:text-3xl">Deterministic Pipeline Flow</h2>
          <button
            type="button"
            onClick={() => onNavigate("scorer")}
            className="text-xs font-mono text-accent hover:underline flex items-center gap-1"
          >
            Open Live Scorer <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
        <div className="overflow-x-auto pb-2">
          <div className="flex items-stretch gap-2 min-w-[760px]">
            {pipelineStages.map((stage, idx) => (
              <div key={stage.name} className="flex items-center gap-2 flex-1">
                <GlassPanel
                  radius="sm"
                  className="p-3.5 flex-1 flex flex-col justify-between min-h-[104px]"
                  style={{ animationDelay: `${idx * 45}ms` }}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[10px] uppercase tracking-wider text-muted">
                      0{idx + 1}
                    </span>
                    <span className="w-1.5 h-1.5 rounded-full bg-accent" />
                  </div>
                  <div className="mt-2">
                    <div className="font-medium text-sm text-ink">{stage.name}</div>
                    <div className="text-[11px] text-muted">{stage.detail}</div>
                  </div>
                  <div className="font-mono text-xs text-accent mt-2">{stage.count}</div>
                </GlassPanel>
                {idx < pipelineStages.length - 1 && (
                  <ArrowRight className="w-4 h-4 text-muted shrink-0" />
                )}
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-3">
          <h2 className="font-serif text-2xl">Balanced Skill × Difficulty Grid</h2>
          <DataTable
            columns={[
              { key: "skill", header: "Skill", render: (r) => <span className="font-mono text-xs">{r.skill}</span> },
              { key: "easy", header: "Easy", align: "right", render: (r) => r.easy },
              { key: "medium", header: "Medium", align: "right", render: (r) => r.medium },
              { key: "hard", header: "Hard", align: "right", render: (r) => r.hard },
              {
                key: "total",
                header: "Total",
                align: "right",
                render: (r) => <span className="text-accent font-medium">{r.total}</span>,
              },
            ]}
            rows={gridRows}
            rowKey={(r) => r.skill}
          />
        </div>

        <div className="space-y-3">
          <h2 className="font-serif text-2xl">Coverage Breakdown</h2>
          <div className="p-5 rounded-md bg-surface border border-hairline-subtle space-y-5">
            <div>
              <div className="text-xs uppercase tracking-wider text-muted mb-2.5">Chart Families</div>
              <div className="flex flex-wrap gap-2">
                {Object.entries(summary.chart_counts).map(([name, count]) => (
                  <Badge key={name} tone="neutral">
                    {name}: {count}
                  </Badge>
                ))}
              </div>
            </div>
            <div className="border-t border-hairline-subtle pt-4">
              <div className="text-xs uppercase tracking-wider text-muted mb-2.5">Axis Regimes</div>
              <div className="flex flex-wrap gap-2">
                {Object.entries(summary.axis_counts).map(([name, count]) => (
                  <Badge key={name} tone={name === "log" || name === "truncated" ? "accent" : "neutral"}>
                    {name}: {count}
                  </Badge>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
