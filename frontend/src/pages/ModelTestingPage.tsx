import { useEffect, useMemo, useRef, useState } from "react";
import type { ExperimentConfig, ExperimentEstimate, ExperimentOutcome, ExperimentProvider, ExperimentRequest, ExperimentRun, TaskRecord } from "../api/types";
import { apiClient } from "../api/client";
import { Badge, GlassPanel } from "../components/ui";

const terminal = new Set(["completed", "completed_with_errors", "failed", "cancelled", "budget_exhausted"]);
const field = "bg-surface-quiet border border-hairline rounded-sm px-3 py-2 text-sm text-ink";

export function ModelTestingPage() {
  const [config, setConfig] = useState<ExperimentConfig | null>(null);
  const [tasks, setTasks] = useState<TaskRecord[]>([]);
  const [selected, setSelected] = useState<Array<{ provider: ExperimentProvider; model: string }>>([]);
  const [mode, setMode] = useState<"all" | "ids" | "filter">("all");
  const [idsText, setIdsText] = useState("");
  const [skill, setSkill] = useState("");
  const [chart, setChart] = useState("");
  const [difficulty, setDifficulty] = useState("");
  const [budget, setBudget] = useState("");
  const [concurrency, setConcurrency] = useState("");
  const [estimate, setEstimate] = useState<ExperimentEstimate | null>(null);
  const [run, setRun] = useState<ExperimentRun | null>(null);
  const [outcomes, setOutcomes] = useState<ExperimentOutcome[]>([]);
  const [history, setHistory] = useState<ExperimentRun[]>([]);
  const [historyOffset, setHistoryOffset] = useState(0);
  const [historyTotal, setHistoryTotal] = useState(0);
  const [modelFilter, setModelFilter] = useState("");
  const [skillFilter, setSkillFilter] = useState("");
  const [outcomeFilter, setOutcomeFilter] = useState("");
  const [inspect, setInspect] = useState<TaskRecord | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const estimateSeq = useRef(0);
  const pollBusy = useRef(false);

  const selection: ExperimentRequest["task_selection"] = useMemo(() => {
    if (mode === "ids") return { mode, task_ids: idsText.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean) };
    if (mode === "filter") return { mode, filters: { ...(skill ? { skill } : {}), ...(chart ? { chart_type: chart } : {}), ...(difficulty ? { "difficulty.level": difficulty } : {}) } };
    return { mode: "all" };
  }, [mode, idsText, skill, chart, difficulty]);
  const request = useMemo<ExperimentRequest | null>(() => selected.length && budget && Number(budget) > 0 ? {
    models: selected,
    task_selection: config?.public_demo ? { ...selection, max_tasks: Math.min(selection.max_tasks ?? 6, 6) } : selection,
    max_spend_usd: Number(budget),
    ...(config?.public_demo ? { max_retries: 0, max_concurrency: 1 } : concurrency ? { max_concurrency: Number(concurrency) } : {}),
  } : null, [selected, selection, budget, concurrency, config?.public_demo]);
  const selectedTasks = useMemo(() => mode === "ids" ? tasks.filter((t) => selection.task_ids?.includes(t.task_id)) : mode === "filter" ? tasks.filter((t) => (!skill || t.skill === skill) && (!chart || (t.chart_type ?? t.difficulty.chart_type) === chart) && (!difficulty || (t.difficulty_level ?? t.difficulty.level) === difficulty)) : tasks, [tasks, mode, selection, skill, chart, difficulty]);

  useEffect(() => {
    let live = true;
    Promise.all([apiClient.getExperimentConfig(), apiClient.getTasks({ limit: 2000 })])
      .then(([c, t]) => { if (live) { setConfig(c); setTasks(t.items); setError(null); } })
      .catch((e: unknown) => { if (live) setError(e instanceof Error ? e.message : "Unable to load experiment configuration"); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, []);

  const refreshHistory = async (offset = historyOffset) => {
    try { const data = await apiClient.listExperiments(50, offset); setHistory(data.items); setHistoryTotal(data.total); }
    catch (e) { setError(e instanceof Error ? e.message : "Unable to load run history"); }
  };
  useEffect(() => { void refreshHistory(historyOffset); }, [historyOffset]);

  useEffect(() => {
    if (!request) { setEstimate(null); return; }
    const seq = ++estimateSeq.current;
    const timer = window.setTimeout(() => {
      setBusy(true);
      apiClient.estimateExperiment(request).then((value) => { if (seq === estimateSeq.current) { setEstimate(value); setError(null); } })
        .catch((e: unknown) => { if (seq === estimateSeq.current) { setEstimate(null); setError(e instanceof Error ? e.message : "Estimate unavailable"); } })
        .finally(() => { if (seq === estimateSeq.current) setBusy(false); });
    }, 350);
    return () => window.clearTimeout(timer);
  }, [request]);

  const loadRun = async (id: string) => {
    try {
      const detail = await apiClient.getExperiment(id);
      setRun(detail.run); setOutcomes(detail.outcomes); setError(null);
      const taskDetails = await Promise.all(detail.run.task_ids.map((taskId) => apiClient.getTask(taskId).catch(() => null)));
      setTasks((previous) => [...previous.filter((t) => !taskDetails.some((n) => n?.task_id === t.task_id)), ...taskDetails.filter((t): t is TaskRecord => t !== null)]);
    } catch (e) { setError(e instanceof Error ? e.message : "Unable to retrieve run"); }
  };
  useEffect(() => {
    if (!run || terminal.has(run.run_status)) return;
    let active = true;
    const timer = window.setInterval(async () => {
      if (!active || pollBusy.current) return;
      pollBusy.current = true;
      try { const detail = await apiClient.getExperiment(run.run_id); if (active) { setRun(detail.run); setOutcomes(detail.outcomes); if (terminal.has(detail.run.run_status)) void refreshHistory(); } }
      catch (e) { if (active) setError(e instanceof Error ? e.message : "Run polling failed"); }
      finally { pollBusy.current = false; }
    }, 1800);
    return () => { active = false; window.clearInterval(timer); };
  }, [run?.run_id, run?.run_status]);

  const start = async () => {
    if (!request || !estimate?.within_budget) return;
    setConfirm(false); setBusy(true);
    try { const created = await apiClient.createExperiment(request); setRun(created.run); setOutcomes([]); await loadRun(created.run.run_id); await refreshHistory(0); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not start experiment"); }
    finally { setBusy(false); }
  };
  const skills = [...new Set(tasks.map((t) => t.skill))].sort();
  const charts = [...new Set(tasks.map((t) => String(t.chart_type ?? t.difficulty.chart_type ?? "")).filter(Boolean))].sort();
  const difficulties = [...new Set(tasks.map((t) => String(t.difficulty_level ?? t.difficulty.level ?? "")).filter(Boolean))].sort();
  const filtered = outcomes.filter((o) => (!modelFilter || `${o.provider}:${o.model}` === modelFilter) && (!skillFilter || tasks.find((t) => t.task_id === o.task_id)?.skill === skillFilter) && (!outcomeFilter || (outcomeFilter === "incorrect" ? o.status === "succeeded" && o.correct === false : outcomeFilter === "successful" ? o.status === "succeeded" && o.correct === true : o.status === outcomeFilter)));
  const currency = (n: number | null | undefined) => n == null ? "—" : `$${n.toFixed(6).replace(/0+$/, "").replace(/\.$/, "")}`;
  const toggleModel = (provider: ExperimentProvider, model: string) => setSelected((old) => old.some((x) => x.provider === provider && x.model === model) ? old.filter((x) => x.provider !== provider || x.model !== model) : config?.public_demo && old.length >= 1 ? old : [...old, { provider, model }]);

  if (loading) return <div className="text-muted">Loading model registry and task data…</div>;
  return <div className="space-y-7 vtf-enter">
    <header><h1 className="font-serif text-3xl sm:text-4xl">Model Testing</h1><p className="text-sm text-muted mt-1">Run supported multimodal models against the same selected task set.</p></header>
    {config?.public_demo && config.provider_available === false && <div role="status" className="p-3 rounded-sm bg-wrong-soft border border-wrong text-wrong text-sm">{config.availability_message ?? "Live model testing is unavailable because the server has no GROQ_API_KEY configured."}</div>}
    {error && <div role="alert" className="p-3 rounded-sm bg-wrong-soft border border-wrong text-wrong text-sm">{error}</div>}
    <div className="grid xl:grid-cols-[minmax(0,1.6fr)_minmax(300px,1fr)] gap-5">
      <GlassPanel className="p-5 space-y-5">
        <h2 className="font-serif text-2xl">Configure experiment</h2>
        <div className="space-y-3"><h3 className="text-xs uppercase tracking-wider text-muted">Models</h3>{config?.providers.map((p) => <div key={p.provider} className="border-b border-hairline-subtle pb-3"><div className="font-medium capitalize mb-2">{p.provider === "google" ? "Google Gemini" : p.provider}</div><div className="grid sm:grid-cols-2 gap-2">{p.models.map((m) => <label key={m} className="flex gap-2 text-xs font-mono items-center"><input type="checkbox" checked={selected.some((x) => x.provider === p.provider && x.model === m)} disabled={(config.public_demo === true && (config.provider_available === false || (selected.length >= 1 && !selected.some((x) => x.provider === p.provider && x.model === m))))} onChange={() => toggleModel(p.provider, m)} />{m}</label>)}</div></div>)}</div>
        <div className="space-y-3"><h3 className="text-xs uppercase tracking-wider text-muted">Tasks · {selectedTasks.length} selected in loaded task set</h3><div className="flex gap-2 flex-wrap">{(["all", "ids", "filter"] as const).map((m) => <button key={m} onClick={() => setMode(m)} className={`px-3 py-1 rounded-sm border text-sm ${mode === m ? "border-accent text-accent" : "border-hairline text-muted"}`}>{m === "ids" ? "Specific IDs" : m === "filter" ? "Filters" : "All tasks"}</button>)}</div>{mode === "ids" && <textarea className={`${field} w-full`} rows={3} placeholder="Paste task IDs separated by spaces or commas" value={idsText} onChange={(e) => setIdsText(e.target.value)} />}{mode === "filter" && <div className="flex gap-2 flex-wrap">{[[skill,setSkill,skills,"Any skill"],[difficulty,setDifficulty,difficulties,"Any difficulty"],[chart,setChart,charts,"Any chart"]].map(([value,setter,options,label]) => <select key={label as string} className={field} value={value as string} onChange={(e) => (setter as (x:string)=>void)(e.target.value)}><option value="">{label as string}</option>{(options as string[]).map((x) => <option key={x}>{x}</option>)}</select>)}</div>}</div>
        <div className="grid sm:grid-cols-2 gap-4"><label className="text-sm">Requested spend budget (USD)<input className={`${field} block w-full mt-1`} type="number" min="0.000001" max={config?.request_schema_limits.max_spend_usd.maximum} step="any" value={budget} onChange={(e) => setBudget(e.target.value)} placeholder="Enter budget" /></label>{config?.public_demo ? <div className="text-sm text-muted">Concurrency: 1 · retries: 0 · max tasks: 6</div> : <label className="text-sm">Concurrency (optional)<input className={`${field} block w-full mt-1`} type="number" min={config?.request_schema_limits.max_concurrency.minimum} max={config?.request_schema_limits.max_concurrency.maximum} value={concurrency} onChange={(e) => setConcurrency(e.target.value)} placeholder={`Backend default ${config?.request_defaults.max_concurrency}`} /></label>}</div>
        <p className="text-xs text-muted">The requested budget is checked by the backend. Cost estimates are not guaranteed provider charges.</p>
        <button disabled={!request || !estimate?.within_budget || busy} onClick={() => setConfirm(true)} className="px-4 py-2 bg-accent text-white rounded-sm disabled:opacity-40">Review and start</button>
      </GlassPanel>
      <GlassPanel className="p-5 space-y-4"><h2 className="font-serif text-2xl">Estimate</h2>{busy && <p className="text-xs text-muted">Updating estimate…</p>}{estimate ? <><p className="text-sm">{estimate.selected_task_count} tasks selected</p>{estimate.per_model.map((m) => <div key={`${m.provider}:${m.model}`} className="flex justify-between text-xs border-b border-hairline-subtle py-2"><span className="font-mono">{m.provider}:{m.model}</span><span>{currency(m.estimated_usd)}</span></div>)}<div className="flex justify-between font-medium"><span>Total estimated</span><span>{currency(estimate.total_estimated_usd)}</span></div><div className="text-xs">Requested budget: {currency(estimate.requested_budget_usd)} · <Badge tone={estimate.within_budget ? "correct" : "wrong"}>{estimate.within_budget ? "Within budget" : "Over budget"}</Badge></div>{estimate.cost_assumptions?.groq && <p className="text-xs text-muted">Groq estimate: ${(estimate.cost_assumptions.groq.input_usd_per_million_tokens).toFixed(2)}/1M input tokens, ${(estimate.cost_assumptions.groq.output_usd_per_million_tokens).toFixed(2)}/1M output tokens; prompt token count uses a UTF-8 byte upper bound, includes {estimate.cost_assumptions.groq.image_input_tokens_per_task} image tokens per task, and reserves up to {estimate.cost_assumptions.groq.max_completion_tokens} output tokens.</p>}<p className="text-xs text-muted">Estimate only; actual provider charges may differ.</p></> : <p className="text-sm text-muted">Select models, tasks, and a valid budget to estimate.</p>}</GlassPanel>
    </div>
    {confirm && request && estimate && <div className="fixed inset-0 z-50 bg-black/60 grid place-items-center p-4"><GlassPanel strong className="max-w-lg w-full p-6 space-y-4"><h2 className="font-serif text-2xl">Confirm experiment</h2><p>{selected.map((x) => `${x.provider}:${x.model}`).join(", ")}</p><p>{estimate.selected_task_count} tasks · estimated {currency(estimate.total_estimated_usd)} · budget {currency(request.max_spend_usd)} · concurrency {request.max_concurrency ?? `default (${config?.request_defaults.max_concurrency})`}</p><p className="text-xs text-muted">The estimate is not a guaranteed charge.</p><div className="flex gap-2"><button onClick={() => void start()} className="px-4 py-2 bg-accent text-white rounded-sm">Start run</button><button onClick={() => setConfirm(false)} className="px-4 py-2 border border-hairline rounded-sm">Cancel</button></div></GlassPanel></div>}
    <section className="grid xl:grid-cols-[minmax(0,1.5fr)_minmax(300px,1fr)] gap-5">
      <GlassPanel className="p-5 space-y-4"><div className="flex justify-between flex-wrap gap-2"><h2 className="font-serif text-2xl">Run results</h2>{run && <Badge tone={terminal.has(run.run_status) ? "correct" : "accent"}>{run.run_status}</Badge>}</div>{run ? <><div className="text-xs font-mono">{run.run_id}</div><div className="grid sm:grid-cols-4 gap-3 text-sm"><div>{run.progress.percent.toFixed(1)}% · {run.progress.completed_calls}/{run.progress.total_calls}</div><div>{run.progress.successful_calls} successful</div><div>{run.progress.failed_calls} failed</div><div>{run.progress.pending_calls} remaining</div></div><div className="text-xs">Estimated {currency(run.spending.estimated_usd)} · Actual known {currency(run.spending.actual_known_usd)}</div>{run.aggregate_metrics && <><div className="font-medium">Overall accuracy: {run.aggregate_metrics.accuracy == null ? "—" : `${(run.aggregate_metrics.accuracy * 100).toFixed(1)}%`} ({run.aggregate_metrics.correct}/{run.aggregate_metrics.succeeded} scored successes)</div><div className="grid md:grid-cols-2 gap-2">{Object.entries(run.aggregate_metrics.by_model).map(([name,m]) => <div key={name} className="border border-hairline rounded-sm p-3 text-xs"><div className="font-mono">{name}</div>Accuracy {m.accuracy == null ? "—" : `${(Number(m.accuracy)*100).toFixed(1)}%`} · {m.succeeded} succeeded · {m.failed} failed</div>)}</div><div className="flex flex-wrap gap-2">{Object.entries(run.aggregate_metrics.by_skill).map(([name,m]) => <Badge key={name}>{name}: {m.accuracy == null ? "—" : `${(Number(m.accuracy)*100).toFixed(1)}%`}</Badge>)}</div><div className="text-xs text-muted">Mean latency {run.aggregate_metrics.latency_ms_mean == null ? "—" : `${run.aggregate_metrics.latency_ms_mean.toFixed(0)} ms`} · Input tokens {run.aggregate_metrics.input_tokens ?? "—"} · Output tokens {run.aggregate_metrics.output_tokens ?? "—"}</div></>}</> : <p className="text-sm text-muted">Create or select a historical run to inspect results.</p>}</GlassPanel>
      <GlassPanel className="p-5 space-y-3"><h2 className="font-serif text-2xl">Run history</h2>{history.map((h) => <button key={h.run_id} onClick={() => void loadRun(h.run_id)} className="block w-full text-left border-b border-hairline-subtle py-2"><div className="flex justify-between"><span className="font-mono text-xs">{h.run_id.slice(0,16)}…</span><Badge>{h.run_status}</Badge></div><div className="text-xs text-muted">{new Date(h.created_at).toLocaleString()} · {h.task_ids.length} tasks · {h.selected_models.map((m) => m.model).join(", ")} · {currency(h.spending.estimated_usd)}</div></button>)}<div className="flex justify-between text-xs"><button disabled={historyOffset===0} onClick={() => setHistoryOffset(Math.max(0,historyOffset-50))}>Previous</button><span>{historyOffset+1}–{Math.min(historyOffset+history.length,historyTotal)} of {historyTotal}</span><button disabled={historyOffset+50>=historyTotal} onClick={() => setHistoryOffset(historyOffset+50)}>Next</button></div></GlassPanel>
    </section>
    {run && <GlassPanel className="p-5 space-y-3"><h2 className="font-serif text-2xl">Task outcomes</h2><div className="flex gap-2 flex-wrap"><select className={field} value={modelFilter} onChange={(e)=>setModelFilter(e.target.value)}><option value="">All models</option>{run.selected_models.map((m)=><option key={m.model} value={`${m.provider}:${m.model}`}>{m.provider}:{m.model}</option>)}</select><select className={field} value={skillFilter} onChange={(e)=>setSkillFilter(e.target.value)}><option value="">All skills</option>{skills.map((s)=><option key={s}>{s}</option>)}</select><select className={field} value={outcomeFilter} onChange={(e)=>setOutcomeFilter(e.target.value)}><option value="">All outcomes</option><option value="successful">Correct</option><option value="incorrect">Incorrect</option><option value="failed">Failed</option><option value="skipped_budget">Skipped: budget</option></select></div><div className="overflow-x-auto"><table className="w-full text-xs"><thead><tr className="text-muted border-b border-hairline"><th className="text-left p-2">Task / model</th><th>Status</th><th>Score</th><th>Latency</th><th>Tokens</th><th>Retries / cache</th><th /></tr></thead><tbody>{filtered.map((o,i)=>{const task=tasks.find((t)=>t.task_id===o.task_id);return <tr key={`${o.task_id}-${o.model}-${i}`} className="border-b border-hairline-subtle"><td className="p-2"><div>{task?.task_id??o.task_id}</div><div className="font-mono text-muted">{o.provider}:{o.model}</div></td><td className="text-center">{o.status}</td><td className="text-center">{o.status==="succeeded"?(o.correct?"Correct":"Incorrect"):"—"}</td><td className="text-center">{o.latency_ms==null?"—":`${o.latency_ms} ms`}</td><td className="text-center">{o.input_tokens??"—"}/{o.output_tokens??"—"}</td><td className="text-center">{o.retry.retries} / {o.cached?"cached":"live"}</td><td><button disabled={!task} onClick={()=>setInspect(task??null)} className="text-accent">Inspect</button></td></tr>})}</tbody></table></div></GlassPanel>}
    {inspect && <div className="fixed inset-0 z-40 bg-black/60 overflow-auto p-4" onClick={()=>setInspect(null)}><GlassPanel strong className="max-w-3xl mx-auto p-5 space-y-3" onClick={(e)=>e.stopPropagation()}><div className="flex justify-between"><h2 className="font-serif text-2xl">{inspect.task_id}</h2><button onClick={()=>setInspect(null)}>Close</button></div><img className="max-h-80 max-w-full object-contain" src={apiClient.resolveImageUrl(inspect.image_url)} /><p>{inspect.question}</p><p>Expected: <code>{JSON.stringify(inspect.reference_answer)}</code></p>{outcomes.filter((o)=>o.task_id===inspect.task_id).map((o,i)=><div key={i} className="border-t border-hairline pt-3 text-sm"><div className="font-mono">{o.provider}:{o.model} · {o.status} · {o.correct==null?"unscored":o.correct?"correct":"incorrect"}</div><pre className="whitespace-pre-wrap text-xs mt-2">{o.raw_response??o.error_message??o.error_type??"No response"}</pre>{o.error_message&&<p className="text-wrong">{o.error_type}: {o.error_message}</p>}</div>)}</GlassPanel></div>}
  </div>;
}
