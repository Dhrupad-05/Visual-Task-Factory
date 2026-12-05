import type {
  FailuresResponse,
  HealthResponse,
  PairsResponse,
  ResultsResponse,
  ScoreResponse,
  SpotcheckResponse,
  SpotcheckRow,
  SummaryResponse,
  TaskFilters,
  TaskRecord,
  TasksListResponse,
  ValidationResponse,
  ExperimentConfig, ExperimentEstimate, ExperimentRequest, ExperimentRunDetail, ExperimentRunList,
  ProviderConnectionTestResult, ProviderCredentialActionResult, ProviderSettingsResponse, ExperimentProvider,
} from "./types";

const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

export type DataSourceMode = "api" | "static-fallback";

class ApiClient {
  public sourceMode: DataSourceMode = "api";

  private async fetchJson<T>(apiPath: string, fallbackPath: string): Promise<T> {
    try {
      const response = await fetch(`${API_BASE}${apiPath}`);
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      this.sourceMode = "api";
      return (await response.json()) as T;
    } catch {
      const fallback = await fetch(fallbackPath);
      if (!fallback.ok) {
        throw new Error(`Both API (${apiPath}) and static fallback (${fallbackPath}) failed`);
      }
      this.sourceMode = "static-fallback";
      return (await fallback.json()) as T;
    }
  }

  public resolveImageUrl(imageUrl: string): string {
    if (this.sourceMode === "static-fallback") {
      const filename = imageUrl.split("/").pop() ?? "";
      return `/sample/images/${filename}`;
    }
    return `${API_BASE}${imageUrl}`;
  }

  public async getHealth(): Promise<HealthResponse> {
    try {
      const response = await fetch(`${API_BASE}/api/health`);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      this.sourceMode = "api";
      return (await response.json()) as HealthResponse;
    } catch {
      this.sourceMode = "static-fallback";
      return {
        status: "offline-fallback",
        data_dir: "/sample",
        mode: "static-fallback",
        artifacts: {
          "dataset.jsonl": true,
          "summary.json": true,
          "results.json": true,
          "pairs.json": true,
          "failures.json": true,
          "validation.json": true,
        },
      };
    }
  }

  public getSummary(): Promise<SummaryResponse> {
    return this.fetchJson<SummaryResponse>("/api/summary", "/sample/summary.json");
  }

  public async getTasks(filters: TaskFilters = {}): Promise<TasksListResponse> {
    const params = new URLSearchParams();
    if (filters.skill) params.set("skill", filters.skill);
    if (filters.difficulty) params.set("difficulty", filters.difficulty);
    if (filters.chart_type) params.set("chart_type", filters.chart_type);
    if (filters.axis_type) params.set("axis_type", filters.axis_type);
    if (filters.status) params.set("status", filters.status);
    if (filters.search) params.set("search", filters.search);
    if (filters.limit !== undefined) params.set("limit", String(filters.limit));
    if (filters.offset !== undefined) params.set("offset", String(filters.offset));
    const query = params.toString();
    try {
      const response = await fetch(`${API_BASE}/api/tasks${query ? `?${query}` : ""}`);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      this.sourceMode = "api";
      return (await response.json()) as TasksListResponse;
    } catch {
      const fallback = await fetch("/sample/tasks.json");
      if (!fallback.ok) throw new Error("Failed to load tasks from API or static fallback");
      this.sourceMode = "static-fallback";
      const all = (await fallback.json()) as TaskRecord[];
      const filtered = all.filter((row) => {
        if (filters.status && filters.status !== "all" && (row.status ?? "kept") !== filters.status) return false;
        if (filters.skill && row.skill !== filters.skill) return false;
        if (filters.difficulty && (row.difficulty_level ?? row.difficulty?.level) !== filters.difficulty) return false;
        if (filters.chart_type && (row.chart_type ?? row.difficulty?.chart_type) !== filters.chart_type) return false;
        if (filters.axis_type && (row.axis_type ?? row.difficulty?.axis_type) !== filters.axis_type) return false;
        if (filters.search) {
          const needle = filters.search.toLowerCase();
          const hit =
            row.task_id.toLowerCase().includes(needle) ||
            row.question.toLowerCase().includes(needle) ||
            row.skill.toLowerCase().includes(needle);
          if (!hit) return false;
        }
        return true;
      });
      const offset = filters.offset ?? 0;
      const limit = filters.limit ?? 250;
      return {
        total: filtered.length,
        limit,
        offset,
        items: filtered.slice(offset, offset + limit),
      };
    }
  }

  public async getTask(taskId: string): Promise<TaskRecord> {
    try {
      const response = await fetch(`${API_BASE}/api/tasks/${encodeURIComponent(taskId)}`);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      this.sourceMode = "api";
      return (await response.json()) as TaskRecord;
    } catch {
      const list = await this.getTasks({ status: "all", limit: 2000 });
      const found = list.items.find((t) => t.task_id === taskId);
      if (!found) throw new Error(`Task ${taskId} not found`);
      return found;
    }
  }

  public getResults(): Promise<ResultsResponse> {
    return this.fetchJson<ResultsResponse>("/api/results", "/sample/results.json");
  }

  public getPairs(): Promise<PairsResponse> {
    return this.fetchJson<PairsResponse>("/api/pairs", "/sample/pairs.json");
  }

  public getFailures(): Promise<FailuresResponse> {
    return this.fetchJson<FailuresResponse>("/api/failures", "/sample/failures.json");
  }

  public getValidation(): Promise<ValidationResponse> {
    return this.fetchJson<ValidationResponse>("/api/validation", "/sample/validation.json");
  }

  private async experimentFetch<T>(path: string, init?: RequestInit): Promise<T> {
    const response = await fetch(`${API_BASE}${path}`, init);
    if (!response.ok) {
      let message = `Experiment API returned HTTP ${response.status}`;
      try { const body = await response.json(); message = body.detail?.message ?? body.detail ?? message; } catch { /* keep status message */ }
      throw new Error(typeof message === "string" ? message : JSON.stringify(message));
    }
    return response.json() as Promise<T>;
  }
  public getExperimentConfig(): Promise<ExperimentConfig> { return this.experimentFetch("/api/experiments/config"); }
  public estimateExperiment(body: ExperimentRequest): Promise<ExperimentEstimate> {
    return this.experimentFetch("/api/experiments/estimate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  }
  public createExperiment(body: ExperimentRequest): Promise<{ run: ExperimentRunDetail["run"] }> {
    return this.experimentFetch("/api/experiments", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  }
  public listExperiments(limit = 50, offset = 0): Promise<ExperimentRunList> {
    return this.experimentFetch(`/api/experiments?limit=${limit}&offset=${offset}`);
  }
  public getExperiment(runId: string): Promise<ExperimentRunDetail> {
    return this.experimentFetch(`/api/experiments/${encodeURIComponent(runId)}`);
  }

  private async providerSettingsFetch<T>(path: string, init?: RequestInit): Promise<T> {
    const response = await fetch(`${API_BASE}${path}`, init);
    if (!response.ok) {
      let message = `Provider settings API returned HTTP ${response.status}`;
      try {
        const body = await response.json();
        message = body.detail?.message ?? message;
      } catch { /* keep safe status text */ }
      throw new Error(typeof message === "string" ? message : `Provider settings API returned HTTP ${response.status}`);
    }
    return response.json() as Promise<T>;
  }
  public getProviderSettings(): Promise<ProviderSettingsResponse> {
    return this.providerSettingsFetch("/api/settings/providers");
  }
  public saveProviderCredential(provider: ExperimentProvider, apiKey: string): Promise<ProviderCredentialActionResult> {
    return this.providerSettingsFetch(`/api/settings/providers/${encodeURIComponent(provider)}`, {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ api_key: apiKey }),
    });
  }
  public removeProviderCredential(provider: ExperimentProvider): Promise<ProviderCredentialActionResult> {
    return this.providerSettingsFetch(`/api/settings/providers/${encodeURIComponent(provider)}`, { method: "DELETE" });
  }
  public testProviderCredential(provider: ExperimentProvider): Promise<ProviderConnectionTestResult> {
    return this.providerSettingsFetch(`/api/settings/providers/${encodeURIComponent(provider)}/test`, { method: "POST" });
  }

  public async getSpotcheck(): Promise<SpotcheckResponse> {
    try {
      const response = await fetch(`${API_BASE}/api/spotcheck`);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      this.sourceMode = "api";
      return (await response.json()) as SpotcheckResponse;
    } catch {
      const fallback = await fetch("/sample/spotcheck.csv");
      if (!fallback.ok) return { total: 0, items: [] };
      this.sourceMode = "static-fallback";
      const text = await fallback.text();
      const items = parseCsvRows(text);
      return { total: items.length, items };
    }
  }

  public async scoreTask(task: TaskRecord, rawText: string): Promise<ScoreResponse> {
    try {
      const response = await fetch(`${API_BASE}/api/score`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ task_id: task.task_id, raw_text: rawText }),
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      this.sourceMode = "api";
      const data = (await response.json()) as ScoreResponse;
      return { ...data, scored_via: "api" };
    } catch {
      return clientFallbackScore(task, rawText);
    }
  }
}

function normalizeText(value: string): string {
  const parts = value.split(/answer:\s*/i);
  const tail = parts[parts.length - 1] ?? "";
  return tail.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
}

function parseNumericStrict(rawText: string): number | null {
  const answerMatch = rawText.match(/answer:\s*([^\n\r]+)/i);
  const target = answerMatch ? answerMatch[1] : rawText;
  const match = target.match(/[-+]?\$?\d[\d,]*(?:\.\d+)?\s*[kKmMbB]?%?/);
  if (!match) return null;
  let token = match[0].replace(/,/g, "").replace(/\$/g, "").trim();
  let multiplier = 1;
  const suffix = token.slice(-1).toLowerCase();
  if (suffix === "k" || suffix === "m" || suffix === "b") {
    multiplier = suffix === "k" ? 1_000 : suffix === "m" ? 1_000_000 : 1_000_000_000;
    token = token.slice(0, -1).trim();
  }
  token = token.replace(/%$/, "").trim();
  const parsed = Number(token);
  return Number.isFinite(parsed) ? parsed * multiplier : null;
}

export function clientFallbackScore(task: TaskRecord, rawText: string): ScoreResponse {
  let parsed: unknown = null;
  let formatFailure = false;
  let correct = false;

  if (task.answer_type === "numeric") {
    const num = parseNumericStrict(rawText);
    if (num === null) {
      formatFailure = true;
    } else {
      parsed = num;
      const truth = Number(task.reference_answer);
      correct = Math.abs(num - truth) <= (task.tolerance ?? 0);
    }
  } else if (task.answer_type === "yes_no") {
    const norm = normalizeText(rawText);
    if (norm.startsWith("yes") || norm === "true") parsed = true;
    else if (norm.startsWith("no") || norm === "false") parsed = false;
    else formatFailure = true;
    correct = !formatFailure && parsed === task.reference_answer;
  } else if (task.answer_type === "choice") {
    const norm = normalizeText(rawText);
    if (!norm) formatFailure = true;
    else {
      parsed = norm;
      correct = norm === normalizeText(String(task.reference_answer));
    }
  } else {
    const trimmed = rawText.trim();
    if (!trimmed) formatFailure = true;
    else {
      parsed = trimmed;
      correct = trimmed === String(task.reference_answer);
    }
  }

  let classification = "other";
  if (formatFailure) classification = "format_failure";
  else if (correct) classification = "correct";
  else {
    const tol = task.tolerance ?? 0;
    const matches: string[] = [];
    for (const [label, val] of Object.entries(task.distractors ?? {})) {
      if (typeof parsed === "number" && typeof val === "number") {
        if (Math.abs(parsed - val) <= tol) matches.push(label);
      } else if (normalizeText(String(parsed)) === normalizeText(String(val))) {
        matches.push(label);
      }
    }
    if (matches.length === 1) classification = matches[0];
    else if (matches.length > 1) classification = "ambiguous";
  }

  let severity = 0;
  if (!correct) {
    if (task.answer_type === "numeric" && typeof parsed === "number" && typeof task.reference_answer === "number") {
      const truth = task.reference_answer;
      severity = truth === 0 ? 1 : Math.min(1, Math.abs(parsed - truth) / Math.abs(truth));
    } else if (Object.values(task.distractors ?? {}).some((d) => normalizeText(String(d)) === normalizeText(String(parsed)))) {
      severity = 1.5;
    } else {
      severity = 1.0;
    }
  }

  return {
    task_id: task.task_id,
    answer_type: task.answer_type,
    reference_answer: task.reference_answer,
    tolerance: task.tolerance,
    distractors: task.distractors ?? {},
    raw_text: rawText,
    parsed,
    correct,
    format_failure: formatFailure,
    classification,
    severity,
    scored_via: "client-fallback",
  };
}

export const apiClient = new ApiClient();

function parseCsvLine(line: string): string[] {
  const cells: string[] = [];
  let cur = "";
  let inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      if (inQuotes && line[i + 1] === '"') {
        cur += '"';
        i++;
      } else {
        inQuotes = !inQuotes;
      }
    } else if (ch === "," && !inQuotes) {
      cells.push(cur);
      cur = "";
    } else {
      cur += ch;
    }
  }
  cells.push(cur);
  return cells;
}

function parseCsvRows(csvText: string): SpotcheckRow[] {
  const lines = csvText.split(/\r?\n/).filter((l) => l.trim().length > 0);
  if (lines.length < 2) return [];
  const headers = parseCsvLine(lines[0]);
  return lines.slice(1).map((line) => {
    const values = parseCsvLine(line);
    const rec: Record<string, string> = {};
    headers.forEach((h, idx) => {
      rec[h] = values[idx] ?? "";
    });
    const filename = (rec.image_path ?? "").split("/").pop() ?? "";
    return {
      task_id: rec.task_id ?? "",
      scene_id: rec.scene_id ?? "",
      image_path: rec.image_path ?? "",
      image_url: filename ? `/api/images/${filename}` : "",
      skill: rec.skill ?? "",
      difficulty_level: rec.difficulty_level ?? "",
      chart_type: rec.chart_type ?? "",
      question: rec.question ?? "",
      reference_answer: rec.reference_answer ?? "",
      tolerance: rec.tolerance ?? "",
      human_agree: rec.human_agree ?? "",
      notes: rec.notes ?? "",
    };
  });
}
