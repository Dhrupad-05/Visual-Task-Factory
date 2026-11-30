import { Badge } from "../components/ui";

export function AboutPage() {
  return (
    <div className="space-y-8 max-w-4xl vtf-enter">
      <header>
        <Badge tone="accent">Methodology</Badge>
        <h1 className="font-serif text-3xl sm:text-4xl mt-2">About Visual Task Factory</h1>
        <p className="text-sm text-muted mt-2 leading-relaxed">
          Visual Task Factory (Track 2) isolates how multimodal language models break on visual
          encodings—logarithmic axes, truncated baselines, dual vertical scales, stacked cumulative
          bars, and multi-panel comparisons—without ever using an LLM to invent ground truth.
        </p>
      </header>

      <section className="p-6 rounded-md bg-surface border border-hairline-subtle space-y-3">
        <h2 className="font-serif text-2xl">Architecture & Guarantees</h2>
        <ul className="space-y-2 text-sm text-muted list-disc pl-5 leading-relaxed">
          <li>
            <strong className="text-ink">Spec-grounded truth:</strong> Reference answers and
            misconception distractors are computed purely from <code className="font-mono">SceneSpec</code>.
            AST boundary tests forbid importing model SDKs into scene, render, or question modules.
          </li>
          <li>
            <strong className="text-ink">Pixel-verified rendering:</strong> Every PNG is drawn
            deterministically with Matplotlib <code className="font-mono">Agg</code> and re-extracted
            back from its recorded pixel boxes before entering the benchmark.
          </li>
          <li>
            <strong className="text-ink">Budget & cache discipline:</strong> Real-provider calls are
            env-gated, cached on <code className="font-mono">SHA-256(model + prompt + image)</code>,
            and strictly bounded by <code className="font-mono">--max-spend-usd</code>.
          </li>
        </ul>
      </section>

      <section className="p-6 rounded-md bg-surface border border-hairline-subtle space-y-3">
        <h2 className="font-serif text-2xl">Honest Limitations</h2>
        <ul className="space-y-2 text-sm text-muted list-disc pl-5 leading-relaxed">
          <li>Charts are synthetic Matplotlib figures, not real-world BI dashboard screenshots.</li>
          <li>
            Reference policies (<code className="font-mono">oracle</code>,{" "}
            <code className="font-mono">pixel_reader</code>,{" "}
            <code className="font-mono">linear_misreader</code>,{" "}
            <code className="font-mono">chance</code>) verify pipeline behavior and diagnostic
            separation—they are never substitutes for real frontier model runs.
          </li>
          <li>Human spot-check labels in <code className="font-mono">data/spotcheck.csv</code> require manual review.</li>
        </ul>
      </section>

      <section className="p-6 rounded-md bg-surface border border-hairline-subtle space-y-3">
        <h2 className="font-serif text-2xl">Reproduce Locally</h2>
        <pre className="p-4 rounded-sm bg-surface-quiet border border-hairline font-mono text-xs text-ink overflow-x-auto leading-relaxed">
{`# 1. Run full backend + frontend tests
make test

# 2. Rebuild balanced dataset, validation.json, and policy benchmarks
make build-data
make bench

# 3. Optional: dry-run cost estimate or real model benchmark (requires env key)
cd backend && python -m vtf.cli bench --models openai:gpt-4o-mini --dry-run
cd backend && python -m vtf.cli bench --models openai:gpt-4o-mini --max-spend-usd 2.00

# 4. Launch API + Web demo
make demo`}
        </pre>
      </section>
    </div>
  );
}
