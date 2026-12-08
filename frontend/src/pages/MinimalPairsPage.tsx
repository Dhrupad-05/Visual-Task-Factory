import { useState } from "react";
import { apiClient } from "../api/client";
import type { PairsResponse } from "../api/types";
import { Badge, CodeAnswer, DataTable, IllustrativeDemoNotice } from "../components/ui";
import { DEMO_DATA_LABEL, DEMO_PAIRS, DEMO_EVALUATORS, type DemoPair } from "../data/demoAnalytics";

export function MinimalPairsPage({ pairs }: { pairs: PairsResponse }) {
  const usesDemoPairs = pairs.items.length === 0;
  const displayed = usesDemoPairs ? DEMO_PAIRS : pairs;
  const [selectedPairId, setSelectedPairId] = useState<string>(displayed.items[0]?.pair_id ?? "");
  const [sliderPct, setSliderPct] = useState<number>(50);

  const activePair =
    displayed.items.find((p) => p.pair_id === selectedPairId) ?? displayed.items[0];
  const demoPairDetails = activePair as Partial<DemoPair>;

  const summaryRows: Array<{
    evaluator: string;
    factor: string;
    pairs: number;
    flip_rate: string;
    accuracy_delta: string;
  }> = [];
  for (const [evaluator, factors] of Object.entries(displayed.summary ?? {})) {
    for (const [factor, stat] of Object.entries(factors)) {
      summaryRows.push({
        evaluator: DEMO_EVALUATORS[evaluator] ?? evaluator,
        factor,
        pairs: stat.pairs,
        flip_rate: `${(stat.flip_rate * 100).toFixed(1)}%`,
        accuracy_delta: `${(stat.accuracy_delta * 100).toFixed(1)}%`,
      });
    }
  }

  return (
    <div className="space-y-8 vtf-enter">
      <header>
        <h1 className="font-serif text-3xl sm:text-4xl">Minimal Pairs</h1>
        <p className="text-sm text-muted mt-1">
          Controlled one-factor variants isolating exactly how single visual changes flip predictions.
        </p>
      </header>
      {usesDemoPairs && <IllustrativeDemoNotice>{DEMO_DATA_LABEL}</IllustrativeDemoNotice>}

      <section className="space-y-3">
        <h2 className="font-serif text-2xl">Flip Rate Summary by Factor</h2>
        <DataTable
          columns={[
            { key: "evaluator", header: "Evaluator", render: (r) => <span className="font-mono text-xs">{r.evaluator}</span> },
            { key: "factor", header: "Factor Changed", render: (r) => <Badge tone="accent">{r.factor}</Badge> },
            { key: "pairs", header: "Pairs", align: "right", render: (r) => r.pairs },
            { key: "flip_rate", header: "Flip Rate", align: "right", render: (r) => r.flip_rate },
            { key: "accuracy_delta", header: "Variant − Base Δ", align: "right", render: (r) => r.accuracy_delta },
          ]}
          rows={summaryRows}
          rowKey={(r) => `${r.evaluator}-${r.factor}`}
        />
      </section>

      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <h2 className="font-serif text-2xl">Pair Inspector</h2>
            <Badge tone="accent">factor: {activePair.factor_changed}</Badge>
          </div>
          <select
            aria-label="Select minimal pair"
            value={activePair.pair_id}
            onChange={(e) => setSelectedPairId(e.target.value)}
            className="bg-surface-quiet border border-hairline rounded-sm px-3 py-1.5 text-xs font-mono text-ink"
          >
            {displayed.items.map((item) => (
              <option key={item.pair_id} value={item.pair_id}>
                {item.pair_id} ({item.factor_changed})
              </option>
            ))}
          </select>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="p-4 rounded-md bg-surface border border-hairline-subtle space-y-3">
            <div className="flex items-center justify-between">
                <Badge tone="neutral">Original · {demoPairDetails.chart_family ?? activePair.base_task.chart_type} · {demoPairDetails.skill ?? activePair.base_task.skill}</Badge>
              <span className="font-mono text-xs text-muted">{activePair.base_task.task_id}</span>
            </div>
            <div className="bg-white rounded-sm p-2">
              <img
                src={apiClient.resolveImageUrl(activePair.base_task.image_url)}
                alt="Base chart"
                className="w-full h-60 object-contain"
              />
            </div>
            <p className="text-xs text-muted">Original question</p>
            <p className="text-sm">{demoPairDetails.original_question ?? activePair.base_task.question}</p>
            <CodeAnswer label="Truth" value={activePair.base_task.reference_answer} tone="correct" />
          </div>

          <div className="p-4 rounded-md bg-surface border border-accent/40 space-y-3">
            <div className="flex items-center justify-between">
              <Badge tone="accent">Modified · {activePair.factor_changed}</Badge>
              <span className="font-mono text-xs text-muted">{activePair.variant_task.task_id}</span>
            </div>
            <div className="bg-white rounded-sm p-2">
              <img
                src={apiClient.resolveImageUrl(activePair.variant_task.image_url)}
                alt="Variant chart"
                className="w-full h-60 object-contain"
              />
            </div>
            <p className="text-xs text-muted">Modified question</p>
            <p className="text-sm">{demoPairDetails.modified_question ?? activePair.variant_task.question}</p>
            <CodeAnswer label="Truth" value={activePair.variant_task.reference_answer} tone="correct" />
          </div>
        </div>

        {demoPairDetails.change_summary && <div className="p-4 rounded-md bg-surface border border-hairline-subtle space-y-1">
          <h3 className="text-xs uppercase tracking-wider text-muted">Controlled change</h3>
          <p className="text-sm">{demoPairDetails.change_summary}</p>
          <p className="text-xs text-muted">{demoPairDetails.usefulness_explanation}</p>
        </div>}

        <div className="p-5 rounded-md bg-surface border border-hairline-subtle space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-xs uppercase tracking-wider text-muted">
              Slider Compare (Base ← {sliderPct}% → Variant)
            </div>
            <input
              type="range"
              aria-label="Pair comparison slider"
              min={0}
              max={100}
              value={sliderPct}
              onChange={(e) => setSliderPct(Number(e.target.value))}
              className="w-48 accent-[#F2A33A]"
            />
          </div>
          <div className="relative max-w-xl mx-auto bg-white rounded-sm overflow-hidden border border-hairline aspect-[4/3]">
            <img
              src={apiClient.resolveImageUrl(activePair.base_task.image_url)}
              alt="Base layer"
              className="absolute inset-0 w-full h-full object-contain"
            />
            <img
              src={apiClient.resolveImageUrl(activePair.variant_task.image_url)}
              alt="Variant layer"
              className="absolute inset-0 w-full h-full object-contain"
              style={{ clipPath: `inset(0 0 0 ${sliderPct}%)` }}
            />
            <div
              aria-hidden="true"
              className="absolute top-0 bottom-0 w-0.5 bg-accent"
              style={{ left: `${sliderPct}%` }}
            />
          </div>
        </div>

        {activePair.outcomes && Object.keys(activePair.outcomes).length > 0 && (
          <DataTable
            columns={[
              { key: "name", header: "Evaluator", render: (r) => <span className="font-mono text-xs">{r.name}</span> },
              {
                key: "base",
                header: "Base Answer",
                render: (r) => (
                  <CodeAnswer value={r.base_answer} tone={r.base_correct ? "correct" : "wrong"} />
                ),
              },
              {
                key: "variant",
                header: "Variant Answer",
                render: (r) => (
                  <CodeAnswer value={r.variant_answer} tone={r.variant_correct ? "correct" : "wrong"} />
                ),
              },
              {
                key: "flipped",
                header: "Flipped?",
                render: (r) => (
                  <Badge tone={r.base_correct !== r.variant_correct ? "wrong" : "neutral"}>
                    {r.base_correct !== r.variant_correct ? "FLIPPED" : "stable"}
                  </Badge>
                ),
              },
            ]}
            rows={Object.entries(activePair.outcomes).map(([name, o]) => ({ name: DEMO_EVALUATORS[name] ?? name, ...o }))}
            rowKey={(r) => r.name}
          />
        )}
      </section>
    </div>
  );
}
