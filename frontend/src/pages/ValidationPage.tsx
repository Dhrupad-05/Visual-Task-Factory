import { useEffect, useMemo, useState } from "react";
import { Download } from "lucide-react";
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
import type { SpotcheckRow, ValidationResponse } from "../api/types";
import { Badge, CodeAnswer, DataTable, Stat } from "../components/ui";

type ReviewVerdict = "agree" | "disagree";
const STORAGE_KEY = "vtf_spotcheck_reviews_v1";

export function ValidationPage({ validation }: { validation: ValidationResponse }) {
  const [spotRows, setSpotRows] = useState<SpotcheckRow[]>([]);
  const [reviews, setReviews] = useState<Record<string, ReviewVerdict>>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      return saved ? (JSON.parse(saved) as Record<string, ReviewVerdict>) : {};
    } catch {
      return {};
    }
  });

  useEffect(() => {
    let active = true;
    apiClient.getSpotcheck().then((res) => {
      if (active) setSpotRows(res.items);
    });
    return () => {
      active = false;
    };
  }, []);

  function setVerdict(taskId: string, verdict: ReviewVerdict | null) {
    setReviews((prev) => {
      const next = { ...prev };
      if (verdict === null) delete next[taskId];
      else next[taskId] = verdict;
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      } catch {
        // Ignore storage errors in restricted environments.
      }
      return next;
    });
  }

  function exportSpotcheckCsv() {
    const header = [
      "task_id",
      "scene_id",
      "image_path",
      "skill",
      "difficulty_level",
      "chart_type",
      "question",
      "reference_answer",
      "tolerance",
      "human_agree",
      "notes",
    ];
    const lines = [
      header.join(","),
      ...spotRows.map((row) => {
        const verdict = reviews[row.task_id];
        const agreeStr = verdict === "agree" ? "1" : verdict === "disagree" ? "0" : "";
        const cells = [
          row.task_id,
          row.scene_id,
          row.image_path,
          row.skill,
          row.difficulty_level,
          row.chart_type,
          row.question,
          row.reference_answer,
          row.tolerance,
          agreeStr,
          row.notes,
        ];
        return cells.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(",");
      }),
    ];
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "spotcheck_reviewed.csv";
    a.click();
    URL.revokeObjectURL(url);
  }

  const reviewedIds = spotRows.filter((r) => reviews[r.task_id] !== undefined);
  const agreedCount = reviewedIds.filter((r) => reviews[r.task_id] === "agree").length;
  const agreementRate =
    reviewedIds.length > 0 ? `${((agreedCount / reviewedIds.length) * 100).toFixed(1)}%` : "Not reviewed";

  // Bin re-extraction errors for histogram.
  const histogramData = useMemo(() => {
    const bins = [
      { bucket: "0.00", count: 0 },
      { bucket: "0.01–0.10", count: 0 },
      { bucket: "0.10–0.50", count: 0 },
      { bucket: "> 0.50", count: 0 },
    ];
    for (const err of validation.reextraction.errors ?? []) {
      if (err.error === 0) bins[0].count += 1;
      else if (err.error <= 0.1) bins[1].count += 1;
      else if (err.error <= 0.5) bins[2].count += 1;
      else bins[3].count += 1;
    }
    return bins;
  }, [validation.reextraction.errors]);

  const textOnlyData = Object.entries(validation.text_only_baseline ?? {}).map(([skill, stat]) => ({
    skill,
    text_only: Number((stat.accuracy * 100).toFixed(1)),
    chance: Number((stat.chance * 100).toFixed(1)),
  }));

  const rejectionReasons = Object.entries(validation.funnel.reasons ?? {}).map(([reason, count]) => ({
    reason,
    count,
  }));

  return (
    <div className="space-y-8 vtf-enter">
      <header>
        <h1 className="font-serif text-3xl sm:text-4xl">Validation & Quality Gates</h1>
        <p className="text-sm text-muted mt-1">
          Validator funnel, golden bad-fixture suite, pixel re-extraction errors, text-only necessity,
          and human spot-check ledger.
        </p>
      </header>

      <section className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <Stat label="Generated" value={validation.funnel.generated} />
        <Stat label="Kept" value={validation.funnel.kept} tone="correct" />
        <Stat label="Rejected" value={validation.funnel.rejected} tone="wrong" />
        <Stat
          label="Duplicates Found"
          value={validation.duplicates.duplicates_found}
          hint={`${validation.duplicates.checked} tasks checked`}
        />
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="space-y-3">
          <h2 className="font-serif text-2xl">Re-extraction Error Histogram</h2>
          <div className="p-4 rounded-md bg-surface border border-hairline-subtle h-72">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={histogramData}>
                <CartesianGrid stroke="var(--vtf-hairline-subtle)" strokeDasharray="3 3" />
                <XAxis dataKey="bucket" stroke="var(--vtf-muted)" tick={{ fontSize: 12, fontFamily: "JetBrains Mono" }} />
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
                <Bar dataKey="count" name="Numeric Tasks" fill="#3FB6A8" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="space-y-3">
          <h2 className="font-serif text-2xl">Text-Only Necessity Baseline vs. Chance</h2>
          <div className="p-4 rounded-md bg-surface border border-hairline-subtle h-72">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={textOnlyData}>
                <CartesianGrid stroke="var(--vtf-hairline-subtle)" strokeDasharray="3 3" />
                <XAxis dataKey="skill" stroke="var(--vtf-muted)" tick={{ fontSize: 11, fontFamily: "JetBrains Mono" }} />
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
                <Legend wrapperStyle={{ fontFamily: "JetBrains Mono", fontSize: "11px" }} />
                <Bar dataKey="text_only" name="Text-Only (%)" fill="#F2A33A" radius={[6, 6, 0, 0]} />
                <Bar dataKey="chance" name="Chance (%)" fill="#9AA3AF" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="space-y-3">
          <h2 className="font-serif text-2xl">Golden Bad-Fixture Suite</h2>
          <DataTable
            columns={[
              { key: "name", header: "Fixture", render: (r) => <span className="font-mono text-xs">{r.name}</span> },
              {
                key: "expected",
                header: "Expected Reason",
                render: (r) => <span className="font-mono text-xs">{r.expected_reason ?? "pass"}</span>,
              },
              {
                key: "status",
                header: "Gate",
                align: "right",
                render: (r) => (
                  <Badge tone={r.passed ? "correct" : "wrong"}>{r.passed ? "PASSED" : "FAILED"}</Badge>
                ),
              },
            ]}
            rows={validation.golden_fixtures}
            rowKey={(r) => r.name}
          />
        </div>

        <div className="space-y-3">
          <h2 className="font-serif text-2xl">Rejection Funnel Reasons</h2>
          <DataTable
            columns={[
              { key: "reason", header: "Reason", render: (r) => <span className="font-mono text-xs">{r.reason}</span> },
              { key: "count", header: "Rejected Count", align: "right", render: (r) => r.count },
            ]}
            rows={rejectionReasons}
            rowKey={(r) => r.reason}
            emptyText="0 rejected tasks in the current dataset build (rejection_rate = 0.00%)."
          />
        </div>
      </section>

      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="font-serif text-2xl">Human Spot-Check Tool ({spotRows.length} Random Tasks)</h2>
            <p className="text-xs text-muted mt-0.5">
              Labels start empty. Record local agreement decisions and export CSV—never fabricated.
            </p>
          </div>
          <div className="flex items-center gap-3">
            <Badge tone={reviewedIds.length > 0 ? "accent" : "neutral"}>
              Reviewed {reviewedIds.length}/{spotRows.length} · Agreement: {agreementRate}
            </Badge>
            <button
              type="button"
              onClick={exportSpotcheckCsv}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-sm border border-hairline bg-surface-elevated text-xs font-mono hover:border-accent"
            >
              <Download className="w-3.5 h-3.5 text-accent" /> Export Reviewed CSV
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {spotRows.map((row) => {
            const verdict = reviews[row.task_id];
            return (
              <div
                key={row.task_id}
                className="p-4 rounded-md bg-surface border border-hairline-subtle flex flex-col justify-between gap-3"
              >
                <div className="space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[11px] text-muted">{row.task_id}</span>
                    <div className="flex gap-1">
                      <Badge tone="neutral">{row.skill}</Badge>
                      <Badge tone="neutral">{row.chart_type}</Badge>
                    </div>
                  </div>
                  {row.image_url && (
                    <div className="bg-white rounded-sm p-1.5">
                      <img
                        src={apiClient.resolveImageUrl(row.image_url)}
                        alt={row.question}
                        className="w-full h-36 object-contain"
                        loading="lazy"
                      />
                    </div>
                  )}
                  <p className="text-sm">{row.question}</p>
                  <div className="flex items-center gap-2">
                    <CodeAnswer label="Ref" value={row.reference_answer} tone="correct" />
                    {row.tolerance && (
                      <span className="font-mono text-[11px] text-muted">±{row.tolerance}</span>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-2 pt-2 border-t border-hairline-subtle">
                  <button
                    type="button"
                    onClick={() => setVerdict(row.task_id, verdict === "agree" ? null : "agree")}
                    className={`flex-1 py-1.5 rounded-sm text-xs font-mono border ${
                      verdict === "agree"
                        ? "bg-correct-soft text-correct border-correct/50"
                        : "bg-surface-quiet text-muted border-hairline hover:text-ink"
                    }`}
                  >
                    Agree
                  </button>
                  <button
                    type="button"
                    onClick={() => setVerdict(row.task_id, verdict === "disagree" ? null : "disagree")}
                    className={`flex-1 py-1.5 rounded-sm text-xs font-mono border ${
                      verdict === "disagree"
                        ? "bg-wrong-soft text-wrong border-wrong/50"
                        : "bg-surface-quiet text-muted border-hairline hover:text-ink"
                    }`}
                  >
                    Disagree
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
