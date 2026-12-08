import { useEffect, useState } from "react";
import { Moon, Sun } from "lucide-react";
import { apiClient } from "./api/client";
import type {
  FailuresResponse,
  HealthResponse,
  PairsResponse,
  ResultsResponse,
  SummaryResponse,
  TaskRecord,
  ValidationResponse,
} from "./api/types";
import { Badge, GlassPanel, Skeleton } from "./components/ui";
import { AboutPage } from "./pages/AboutPage";
import { DecisionImpactPage } from "./pages/DecisionImpactPage";
import { FailureLabPage } from "./pages/FailureLabPage";
import { LiveScorerPage } from "./pages/LiveScorerPage";
import { MinimalPairsPage } from "./pages/MinimalPairsPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ResultsPage } from "./pages/ResultsPage";
import { TaskExplorerPage } from "./pages/TaskExplorerPage";
import { ValidationPage } from "./pages/ValidationPage";
import { ModelTestingPage } from "./pages/ModelTestingPage";
import { ProviderSettingsPage } from "./pages/ProviderSettingsPage";

type PageId =
  | "overview"
  | "explorer"
  | "scorer"
  | "results"
  | "failures"
  | "pairs"
  | "impact"
  | "validation"
  | "model-testing"
  | "settings"
  | "about";

const PUBLIC_DEMO = import.meta.env.VITE_PUBLIC_DEMO === "true";

const NAV_ITEMS: Array<{ id: PageId; label: string }> = [
  { id: "overview", label: "Overview" },
  { id: "explorer", label: "Task Explorer" },
  { id: "scorer", label: "Live Scorer" },
  { id: "results", label: "Results" },
  { id: "failures", label: "Failure Lab" },
  { id: "pairs", label: "Minimal Pairs" },
  { id: "impact", label: "Decision Impact" },
  { id: "validation", label: "Validation" },
  { id: "model-testing", label: "Model Testing" },
  { id: "settings", label: "Settings" },
  { id: "about", label: "About" },
];

function initialPage(): PageId {
  const params = new URLSearchParams(window.location.search);
  const queryPage = params.get("page");
  const hashPage = window.location.hash.replace(/^#/, "");
  const candidate = (queryPage || hashPage || "overview") as PageId;
  return NAV_ITEMS.some((item) => item.id === candidate)
    && !(PUBLIC_DEMO && candidate === "settings")
    ? candidate
    : "overview";
}

export default function App() {
  const [page, setPage] = useState<PageId>(initialPage);
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [summary, setSummary] = useState<SummaryResponse | null>(null);
  const [results, setResults] = useState<ResultsResponse | null>(null);
  const [pairs, setPairs] = useState<PairsResponse | null>(null);
  const [failures, setFailures] = useState<FailuresResponse | null>(null);
  const [validation, setValidation] = useState<ValidationResponse | null>(null);
  const [tasks, setTasks] = useState<TaskRecord[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  useEffect(() => {
    const onHash = () => setPage(initialPage());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    let active = true;
    Promise.all([
      apiClient.getHealth(),
      apiClient.getSummary(),
      apiClient.getResults(),
      apiClient.getPairs(),
      apiClient.getFailures(),
      apiClient.getValidation(),
      apiClient.getTasks({ limit: 400 }),
    ])
      .then(([h, s, r, p, f, v, t]) => {
        if (!active) return;
        setHealth(h);
        setSummary(s);
        setResults(r);
        setPairs(p);
        setFailures(f);
        setValidation(v);
        setTasks(t.items);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load benchmark data");
      });
    return () => {
      active = false;
    };
  }, []);

  function navigate(next: string) {
    const valid = NAV_ITEMS.some((i) => i.id === next)
      && !(PUBLIC_DEMO && next === "settings")
      ? (next as PageId)
      : "overview";
    setPage(valid);
    window.history.replaceState(null, "", `#${valid}`);
  }

  const ready = summary && results && pairs && failures && validation;

  return (
    <div className="min-h-screen flex flex-col">
      <header className="sticky top-0 z-40 px-3 sm:px-6 pt-3">
        <GlassPanel strong radius="md" className="max-w-7xl mx-auto px-4 py-2.5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => navigate("overview")}
              className="text-left flex items-baseline gap-2"
            >
              <span className="font-serif text-xl sm:text-2xl text-ink">Visual Task Factory</span>
              <span className="font-mono text-[10px] uppercase tracking-widest text-accent hidden sm:inline">
                Forensics
              </span>
            </button>
          </div>

          <nav aria-label="Primary navigation" className="flex flex-wrap items-center gap-1">
            {NAV_ITEMS.filter((item) => !(PUBLIC_DEMO && item.id === "settings")).map((item) => {
              const active = page === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  aria-current={active ? "page" : undefined}
                  onClick={() => navigate(item.id)}
                  className={`px-2.5 py-1 rounded-[10px] text-xs font-medium transition-colors duration-fast ${
                    active
                      ? "bg-accent-soft text-accent border border-accent/40"
                      : "text-muted hover:text-ink border border-transparent"
                  }`}
                >
                  {item.label}
                </button>
              );
            })}
          </nav>

          <div className="flex items-center gap-2">
            <Badge tone={health?.mode === "static-fallback" ? "accent" : "correct"}>
              {health?.mode ?? "connecting"}
            </Badge>
            <button
              type="button"
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
              className="p-1.5 rounded-sm border border-hairline text-muted hover:text-ink"
            >
              {theme === "dark" ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>
          </div>
        </GlassPanel>
      </header>

      <main className="flex-1 w-full max-w-7xl mx-auto px-4 sm:px-6 py-8">
        {PUBLIC_DEMO && (
          <div role="status" className="mb-6 p-3 rounded-md border border-accent/40 bg-accent-soft text-sm text-ink">
            Public demo: benchmark exploration and scoring are read-only. Groq model testing is available with server-managed credentials; provider settings stay private. Each run is limited to 6 tasks, 1 model, concurrency 1, no retries, and a $0.05 budget ceiling.
          </div>
        )}
        {error && (
          <div className="p-4 rounded-md bg-wrong-soft border border-wrong text-wrong font-mono text-sm mb-6">
            {error}
          </div>
        )}

        {!ready ? (
          <div className="space-y-4">
            <Skeleton className="h-28" />
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
              <Skeleton />
              <Skeleton />
              <Skeleton />
              <Skeleton />
            </div>
            <Skeleton className="h-64" />
          </div>
        ) : (
          <>
            {page === "overview" && (
              <OverviewPage
                summary={summary}
                validation={validation}
                results={results}
                failures={failures}
                onNavigate={navigate}
              />
            )}
            {page === "explorer" && <TaskExplorerPage />}
            {page === "scorer" && <LiveScorerPage tasks={tasks} />}
            {page === "results" && <ResultsPage results={results} />}
            {page === "failures" && <FailureLabPage failures={failures} />}
            {page === "pairs" && <MinimalPairsPage pairs={pairs} />}
            {page === "impact" && <DecisionImpactPage results={results} />}
            {page === "validation" && <ValidationPage validation={validation} />}
            {page === "model-testing" && <ModelTestingPage />}
            {!PUBLIC_DEMO && page === "settings" && <ProviderSettingsPage />}
            {page === "about" && <AboutPage />}
          </>
        )}
      </main>

      <footer className="border-t border-hairline-subtle py-6 px-4 sm:px-6 text-xs text-muted">
        <div className="max-w-7xl mx-auto flex flex-wrap items-center justify-between gap-2 font-mono">
          <span>Visual Task Factory · Spec-derived ground truth only</span>
          <span>API mode: {health?.mode ?? "unknown"}</span>
        </div>
      </footer>
    </div>
  );
}
