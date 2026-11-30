import { useEffect, useState } from "react";
import { apiClient } from "./api/client";
import type { HealthResponse, SummaryResponse, TaskRecord } from "./api/types";

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [summary, setSummary] = useState<SummaryResponse | null>(null);
  const [tasks, setTasks] = useState<TaskRecord[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([apiClient.getHealth(), apiClient.getSummary(), apiClient.getTasks({ limit: 12 })])
      .then(([h, s, t]) => {
        if (!active) return;
        setHealth(h);
        setSummary(s);
        setTasks(t.items);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load data");
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <main className="min-h-screen bg-bg text-ink p-8 max-w-6xl mx-auto">
      <header className="mb-8 border-b border-hairline pb-4 flex items-baseline justify-between">
        <div>
          <h1 className="font-serif text-4xl">Visual Task Factory</h1>
          <p className="text-sm text-muted mt-1">
            Phase 1 vertical slice — source: {health?.mode ?? "loading..."}
          </p>
        </div>
        <span className="font-mono text-xs px-3 py-1 rounded-sm border border-hairline">
          {health?.status ?? "connecting"}
        </span>
      </header>
      {error && <p className="text-wrong font-mono text-sm">{error}</p>}
      {summary && (
        <section className="grid grid-cols-2 sm:grid-cols-4 gap-4 mb-8">
          <div className="p-4 rounded-md bg-surface border border-hairline">
            <div className="text-xs text-muted">Generated</div>
            <div className="font-mono text-2xl mt-1">{summary.generated}</div>
          </div>
          <div className="p-4 rounded-md bg-surface border border-hairline">
            <div className="text-xs text-muted">Kept</div>
            <div className="font-mono text-2xl mt-1 text-correct">{summary.kept}</div>
          </div>
          <div className="p-4 rounded-md bg-surface border border-hairline">
            <div className="text-xs text-muted">Rejected</div>
            <div className="font-mono text-2xl mt-1 text-wrong">{summary.rejected}</div>
          </div>
          <div className="p-4 rounded-md bg-surface border border-hairline">
            <div className="text-xs text-muted">Policies / Models</div>
            <div className="font-mono text-2xl mt-1">
              {summary.policies_run} / {summary.models_run}
            </div>
          </div>
        </section>
      )}
      <section className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {tasks.map((task) => (
          <article key={task.task_id} className="p-4 rounded-md bg-surface border border-hairline">
            <img
              src={apiClient.resolveImageUrl(task.image_url)}
              alt={task.question}
              className="w-full h-40 object-contain bg-white rounded-sm mb-3"
            />
            <div className="font-mono text-xs text-accent">{task.skill} · {task.subskill}</div>
            <p className="text-sm mt-1">{task.question}</p>
          </article>
        ))}
      </section>
    </main>
  );
}
