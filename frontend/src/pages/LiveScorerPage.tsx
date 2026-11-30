import { useEffect, useMemo, useState } from "react";
import { Play } from "lucide-react";
import { apiClient } from "../api/client";
import type { ScoreResponse, TaskRecord } from "../api/types";
import { Badge, CodeAnswer, GlassPanel } from "../components/ui";

function pickFiveDemoTasks(tasks: TaskRecord[]): TaskRecord[] {
  const wanted = [
    (t: TaskRecord) => t.skill === "reading" && t.axis_type === "log",
    (t: TaskRecord) => t.skill === "multi_step" && t.axis_type === "truncated",
    (t: TaskRecord) => t.skill === "reading" && t.chart_type === "dual_axis",
    (t: TaskRecord) => t.skill === "reading" && t.chart_type === "stacked",
    (t: TaskRecord) => t.skill === "comparison",
  ];
  const picked: TaskRecord[] = [];
  for (const pred of wanted) {
    const hit = tasks.find((t) => pred(t) && !picked.some((p) => p.task_id === t.task_id));
    if (hit) picked.push(hit);
  }
  for (const t of tasks) {
    if (picked.length >= 5) break;
    if (!picked.some((p) => p.task_id === t.task_id)) picked.push(t);
  }
  return picked;
}

function ToleranceNumberLine({
  truth,
  tolerance,
  parsed,
  distractors,
}: {
  truth: number;
  tolerance: number;
  parsed: number | null;
  distractors: Record<string, unknown>;
}) {
  const numericDistractors = Object.entries(distractors).filter(
    ([, v]) => typeof v === "number" && Number.isFinite(v)
  ) as Array<[string, number]>;
  const points = [truth - tolerance, truth + tolerance, ...numericDistractors.map(([, v]) => v)];
  if (parsed !== null && Number.isFinite(parsed)) points.push(parsed);
  const rawMin = Math.min(...points);
  const rawMax = Math.max(...points);
  const pad = Math.max(2, (rawMax - rawMin) * 0.15);
  const min = rawMin - pad;
  const max = rawMax + pad;
  const span = Math.max(1e-6, max - min);
  const xOf = (val: number) => 40 + ((val - min) / span) * 520;

  const bandLeft = xOf(truth - tolerance);
  const bandRight = xOf(truth + tolerance);
  const inBand = parsed !== null && Math.abs(parsed - truth) <= tolerance;

  return (
    <div className="p-4 rounded-sm bg-surface-quiet border border-hairline-subtle">
      <div className="text-[11px] uppercase tracking-wider text-muted mb-2">
        Tolerance Band Number Line (truth ± {tolerance})
      </div>
      <svg viewBox="0 0 600 112" className="w-full h-28">
        <line x1="40" y1="52" x2="560" y2="52" stroke="var(--vtf-hairline)" strokeWidth="2" />
        <rect
          x={bandLeft}
          y="42"
          width={Math.max(4, bandRight - bandLeft)}
          height="20"
          rx="4"
          fill="var(--vtf-correct-soft)"
          stroke="var(--vtf-correct)"
          strokeWidth="1.5"
        />
        {numericDistractors.map(([name, val], idx) => (
          <g key={name}>
            <circle cx={xOf(val)} cy="52" r="5" fill="var(--vtf-accent)" />
            <text
              x={xOf(val)}
              y={idx % 2 === 0 ? 82 : 98}
              textAnchor="middle"
              fill="var(--vtf-accent)"
              fontSize="10"
              fontFamily="JetBrains Mono"
            >
              {name.slice(0, 14)} ({val})
            </text>
          </g>
        ))}
        <circle cx={xOf(truth)} cy="52" r="5" fill="var(--vtf-correct)" />
        <text
          x={xOf(truth)}
          y="22"
          textAnchor="middle"
          fill="var(--vtf-correct)"
          fontSize="11"
          fontFamily="JetBrains Mono"
        >
          truth={truth}
        </text>
        {parsed !== null && Number.isFinite(parsed) && (
          <g>
            <line
              x1={xOf(parsed)}
              y1="30"
              x2={xOf(parsed)}
              y2="68"
              stroke={inBand ? "var(--vtf-correct)" : "var(--vtf-wrong)"}
              strokeWidth="2.5"
            />
            <text
              x={xOf(parsed)}
              y="36"
              textAnchor="middle"
              fill={inBand ? "var(--vtf-correct)" : "var(--vtf-wrong)"}
              fontSize="11"
              fontFamily="JetBrains Mono"
            >
              pred={parsed}
            </text>
          </g>
        )}
      </svg>
    </div>
  );
}

export function LiveScorerPage({ tasks }: { tasks: TaskRecord[] }) {
  const demoTasks = useMemo(() => pickFiveDemoTasks(tasks), [tasks]);
  const [selectedId, setSelectedId] = useState<string>("");
  const [rawInput, setRawInput] = useState<string>("");
  const [result, setResult] = useState<ScoreResponse | null>(null);
  const [scoring, setScoring] = useState(false);

  const activeTask = useMemo(() => {
    const byId = tasks.find((t) => t.task_id === selectedId);
    return byId ?? demoTasks[0] ?? tasks[0] ?? null;
  }, [tasks, demoTasks, selectedId]);

  useEffect(() => {
    if (activeTask && !selectedId) {
      setSelectedId(activeTask.task_id);
      const refStr =
        typeof activeTask.reference_answer === "boolean"
          ? activeTask.reference_answer
            ? "yes"
            : "no"
          : String(activeTask.reference_answer);
      setRawInput(`Answer: ${refStr}`);
    }
  }, [activeTask, selectedId]);

  async function runScore(overrideInput?: string) {
    if (!activeTask) return;
    const text = overrideInput ?? rawInput;
    setScoring(true);
    try {
      const scored = await apiClient.scoreTask(activeTask, text);
      setResult(scored);
    } finally {
      setScoring(false);
    }
  }

  if (!activeTask) {
    return <div className="text-muted text-sm">No tasks loaded for live scoring.</div>;
  }

  const firstDistractor = Object.entries(activeTask.distractors ?? {})[0];
  const refFormatted =
    typeof activeTask.reference_answer === "boolean"
      ? activeTask.reference_answer
        ? "yes"
        : "no"
      : String(activeTask.reference_answer);

  return (
    <div className="space-y-6 vtf-enter">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <Badge tone="accent">Interactive Evaluation</Badge>
          <h1 className="font-serif text-3xl sm:text-4xl mt-2">Live Scorer</h1>
          <p className="text-sm text-muted mt-1">
            Separates right from wrong via strict <code className="font-mono">Answer:</code> parsing,
            tolerance bands, misconception matching, and decision severity.
          </p>
        </div>
      </header>

      <GlassPanel radius="md" className="p-4 space-y-3">
        <div className="text-xs uppercase tracking-wider text-muted">
          Cached 5-Task Demo Script (one-click switch)
        </div>
        <div className="flex flex-wrap gap-2">
          {demoTasks.map((t, idx) => (
            <button
              key={t.task_id}
              type="button"
              onClick={() => {
                setSelectedId(t.task_id);
                const ref =
                  typeof t.reference_answer === "boolean"
                    ? t.reference_answer
                      ? "yes"
                      : "no"
                    : String(t.reference_answer);
                const next = `Answer: ${ref}`;
                setRawInput(next);
                setResult(null);
              }}
              className={`px-3 py-1.5 rounded-sm text-xs font-mono border transition-colors duration-fast ${
                activeTask.task_id === t.task_id
                  ? "bg-accent-soft text-accent border-accent/50"
                  : "bg-surface-quiet text-muted border-hairline hover:text-ink"
              }`}
            >
              0{idx + 1}. {t.chart_type} · {t.axis_type} · {t.skill}
            </button>
          ))}
        </div>
      </GlassPanel>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="p-5 rounded-md bg-surface border border-hairline-subtle space-y-4">
          <div className="flex items-center justify-between gap-2">
            <select
              aria-label="Pick any task"
              value={activeTask.task_id}
              onChange={(e) => {
                const nextTask = tasks.find((t) => t.task_id === e.target.value);
                setSelectedId(e.target.value);
                setResult(null);
                if (nextTask) {
                  setRawInput(
                    `Answer: ${
                      typeof nextTask.reference_answer === "boolean"
                        ? nextTask.reference_answer
                          ? "yes"
                          : "no"
                        : String(nextTask.reference_answer)
                    }`
                  );
                }
              }}
              className="bg-surface-quiet border border-hairline rounded-sm px-3 py-1.5 text-xs font-mono text-ink w-full"
            >
              {tasks.slice(0, 80).map((t) => (
                <option key={t.task_id} value={t.task_id}>
                  {t.task_id} ({t.skill} · {t.chart_type} · {t.axis_type})
                </option>
              ))}
            </select>
          </div>
          <div className="bg-white rounded-sm p-2 border border-hairline">
            <img
              src={apiClient.resolveImageUrl(activeTask.image_url)}
              alt={activeTask.question}
              className="w-full h-64 object-contain"
            />
          </div>
          <div className="space-y-1">
            <div className="flex gap-1.5">
              <Badge tone="accent">{activeTask.skill}</Badge>
              <Badge tone="neutral">{activeTask.answer_type}</Badge>
            </div>
            <p className="text-base font-medium pt-1">{activeTask.question}</p>
          </div>
        </div>

        <div className="p-5 rounded-md bg-surface border border-hairline-subtle space-y-4 flex flex-col justify-between">
          <div className="space-y-4">
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => {
                  const txt = `Looking at the plotted mark.\nAnswer: ${refFormatted}`;
                  setRawInput(txt);
                  void runScore(txt);
                }}
                className="px-3 py-1.5 rounded-sm text-xs font-mono border border-correct/40 bg-correct-soft text-correct"
              >
                Try Correct Answer
              </button>
              {firstDistractor && (
                <button
                  type="button"
                  onClick={() => {
                    const txt = `Reading directly off axis.\nAnswer: ${String(firstDistractor[1])}`;
                    setRawInput(txt);
                    void runScore(txt);
                  }}
                  className="px-3 py-1.5 rounded-sm text-xs font-mono border border-wrong/40 bg-wrong-soft text-wrong"
                >
                  Try Trap ({firstDistractor[0]})
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  const txt = "I cannot determine the exact number from this chart.";
                  setRawInput(txt);
                  void runScore(txt);
                }}
                className="px-3 py-1.5 rounded-sm text-xs font-mono border border-hairline text-muted hover:text-ink"
              >
                Try Format Failure
              </button>
            </div>

            <div>
              <label htmlFor="scorer-input" className="block text-xs uppercase tracking-wider text-muted mb-1.5">
                Model Response or Typed Answer
              </label>
              <textarea
                id="scorer-input"
                rows={3}
                value={rawInput}
                onChange={(e) => setRawInput(e.target.value)}
                className="w-full bg-surface-quiet border border-hairline rounded-sm p-3 font-mono text-sm text-ink"
                placeholder="Reasoning...\nAnswer: 42.5"
              />
            </div>

            <button
              type="button"
              onClick={() => void runScore()}
              disabled={scoring}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-sm bg-accent text-bg font-medium text-sm hover:opacity-90 disabled:opacity-50"
            >
              <Play className="w-4 h-4" />
              {scoring ? "Scoring..." : "Score Response"}
            </button>

            {result && (
              <div className="space-y-4 pt-3 border-t border-hairline-subtle">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Badge tone={result.correct ? "correct" : "wrong"}>
                      {result.correct
                        ? "VERDICT: CORRECT"
                        : result.format_failure
                          ? "VERDICT: FORMAT FAILURE"
                          : "VERDICT: WRONG"}
                    </Badge>
                    <Badge tone="accent">class: {result.classification}</Badge>
                  </div>
                  <span className="font-mono text-[11px] text-muted">
                    via {result.scored_via ?? "api"}
                  </span>
                </div>

                <div className="grid grid-cols-3 gap-3">
                  <div className="p-3 rounded-sm bg-surface-quiet border border-hairline-subtle">
                    <div className="text-[10px] uppercase text-muted">Parsed</div>
                    <div className="mt-1">
                      <CodeAnswer value={result.parsed} tone={result.correct ? "correct" : "wrong"} />
                    </div>
                  </div>
                  <div className="p-3 rounded-sm bg-surface-quiet border border-hairline-subtle">
                    <div className="text-[10px] uppercase text-muted">Reference</div>
                    <div className="mt-1">
                      <CodeAnswer value={result.reference_answer} tone="correct" />
                    </div>
                  </div>
                  <div className="p-3 rounded-sm bg-surface-quiet border border-hairline-subtle">
                    <div className="text-[10px] uppercase text-muted">Severity</div>
                    <div className="font-mono text-lg mt-1 text-ink">
                      {result.severity.toFixed(3)}
                    </div>
                  </div>
                </div>

                {activeTask.answer_type === "numeric" && typeof activeTask.reference_answer === "number" && (
                  <ToleranceNumberLine
                    truth={activeTask.reference_answer}
                    tolerance={activeTask.tolerance ?? 0.5}
                    parsed={typeof result.parsed === "number" ? result.parsed : null}
                    distractors={activeTask.distractors ?? {}}
                  />
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
