export interface PixelBoxRecord {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export interface TaskRecord {
  task_id: string;
  image_path: string;
  image_url: string;
  scene_id: string;
  skill: string;
  subskill: string;
  question: string;
  answer_type: "numeric" | "choice" | "yes_no" | "set" | "text";
  choices: string[] | null;
  reference_answer: unknown;
  tolerance: number | null;
  difficulty: Record<string, unknown>;
  validation: Record<string, unknown>;
  distractors: Record<string, unknown>;
  pair_id: string | null;
  variant_of: string | null;
  factor_changed: string | null;
  severity_params: Record<string, unknown>;
  chart_type?: string;
  axis_type?: string;
  difficulty_level?: string;
  status?: string;
  evidence_boxes?: Record<string, PixelBoxRecord[]>;
  scene_spec?: Record<string, unknown>;
}

export interface HealthResponse {
  status: string;
  data_dir: string;
  mode: string;
  artifacts: Record<string, boolean>;
}

export interface SummaryResponse {
  source_mode?: string;
  generated: number;
  kept: number;
  rejected: number;
  rejection_rate: number;
  reextraction_agreement: number | null;
  models_run: number;
  policies_run: number;
  skill_counts: Record<string, number>;
  difficulty_grid: Record<string, Record<string, number>>;
  chart_counts: Record<string, number>;
  axis_counts: Record<string, number>;
}

export interface TasksListResponse {
  total: number;
  limit: number;
  offset: number;
  items: TaskRecord[];
}

export interface TaskFilters {
  skill?: string;
  difficulty?: string;
  chart_type?: string;
  axis_type?: string;
  status?: string;
  search?: string;
  limit?: number;
  offset?: number;
}

export interface EvalEntry {
  name: string;
  kind: "policy" | "model";
  accuracy: number;
  ci_low: number;
  ci_high: number;
  severity_weighted_accuracy: number;
  format_failures: number;
  total: number;
  correct: number;
  by_skill: Record<
    string,
    { correct: number; total: number; accuracy: number; ci_low: number; ci_high: number }
  >;
  breakpoints?: Record<string, string | null>;
}

export interface ResultsResponse {
  policies: EvalEntry[];
  models: EvalEntry[];
  skill_model_matrix: Array<Record<string, unknown>>;
  degradation_curves: Record<string, Record<string, Record<string, { accuracy: number; ci_low: number; ci_high: number; total: number }>>>;
  breakpoints: Record<string, Record<string, string | null>>;
  severity_sensitivity?: Array<Record<string, unknown>>;
  note?: string;
}

export interface PairsResponse {
  summary: Record<string, Record<string, { pairs: number; flip_rate: number; accuracy_delta: number }>>;
  items: Array<{
    pair_id: string;
    factor_changed: string;
    base_task: TaskRecord;
    variant_task: TaskRecord;
    outcomes?: Record<string, { base_correct: boolean; variant_correct: boolean; base_answer: unknown; variant_answer: unknown }>;
  }>;
}

export interface FailuresResponse {
  by_model: Record<
    string,
    {
      kind: "policy" | "model";
      wrong_total: number;
      explained_count: number;
      explained_rate: number;
      counts: Record<string, number>;
    }
  >;
  examples: Array<{
    model: string;
    kind: "policy" | "model";
    task_id: string;
    question: string;
    image_url: string;
    reference_answer: unknown;
    raw_text: string;
    parsed: unknown;
    classification: string;
    matched_distractor?: unknown;
  }>;
  coverage: Record<string, number>;
  collision_rate: number;
}

export interface ValidationResponse {
  funnel: {
    generated: number;
    kept: number;
    rejected: number;
    reasons: Record<string, number>;
  };
  reextraction: {
    agreement: number | null;
    checked?: number;
    errors: Array<{ task_id: string; error: number; tolerance: number }>;
  };
  text_only_baseline: Record<string, { accuracy: number; chance: number; total: number }>;
  golden_fixtures: Array<{ name: string; expected_reason: string; actual_reason: string | null; passed: boolean }>;
  duplicates: { checked: number; duplicates_found: number };
}

export interface SpotcheckRow {
  task_id: string;
  scene_id: string;
  image_path: string;
  image_url: string;
  skill: string;
  difficulty_level: string;
  chart_type: string;
  question: string;
  reference_answer: string;
  tolerance: string;
  human_agree: string;
  notes: string;
}

export interface SpotcheckResponse {
  total: number;
  items: SpotcheckRow[];
}

export interface ScoreResponse {
  task_id: string;
  answer_type: string;
  reference_answer: unknown;
  tolerance: number | null;
  distractors: Record<string, unknown>;
  raw_text: string;
  parsed: unknown;
  correct: boolean;
  format_failure: boolean;
  classification: string;
  severity: number;
  scored_via?: "api" | "client-fallback";
}

export type ExperimentProvider = "openai" | "anthropic" | "google" | "groq";
export type ProviderCredentialSource = "website" | "environment" | null;
export interface ProviderCredentialStatus {
  provider: ExperimentProvider;
  name: string;
  configured: boolean;
  credential_source: ProviderCredentialSource;
  has_saved_credential: boolean;
}
export interface ProviderSettingsResponse {
  providers: ProviderCredentialStatus[];
  credential_storage: "available" | "unavailable";
}
export interface ProviderCredentialActionResult {
  provider: ExperimentProvider;
  configured: boolean;
  credential_source: ProviderCredentialSource;
  has_saved_credential: boolean;
  message: string;
}
export interface ProviderConnectionTestResult {
  provider: ExperimentProvider;
  success: boolean;
  category: "success" | "authentication_failure" | "rate_limited" | "invalid_model" | "provider_unavailable" | "provider_error";
  credential_source: Exclude<ProviderCredentialSource, null>;
  message: string;
  http_status?: number;
}
export interface ExperimentConfig {
  providers: Array<{ provider: ExperimentProvider; models: string[]; supports_image_input: boolean }>;
  public_demo?: boolean;
  provider_available?: boolean | null;
  availability_message?: string | null;
  request_defaults: { timeout_seconds: number; max_retries: number; max_concurrency: number };
  request_schema_limits: {
    max_models: number;
    max_tasks?: number;
    max_concurrency: { minimum: number; maximum: number };
    max_spend_usd: { minimum_exclusive: number; maximum: number };
    timeout_seconds: { minimum_exclusive: number; maximum: number };
    max_retries: { minimum: number; maximum: number };
  };
}
export interface ExperimentRequest {
  models: Array<{ provider: ExperimentProvider; model: string }>;
  task_selection: { mode: "all" | "ids" | "filter"; task_ids?: string[]; filters?: Record<string, string | string[]>; max_tasks?: number };
  max_spend_usd: number;
  timeout_seconds?: number;
  max_retries?: number;
  max_concurrency?: number;
  prompt_version?: string;
}
export interface ExperimentRun {
  run_id: string; created_at: string; updated_at: string;
  selected_models: Array<{ provider: string; model: string }>;
  task_ids: string[]; run_status: string;
  progress: { total_calls: number; completed_calls: number; successful_calls: number; failed_calls: number; skipped_calls: number; pending_calls: number; percent: number };
  spending: { estimated_usd: number; actual_known_usd: number; max_spend_usd: number; estimate_is_guaranteed: false };
  aggregate_metrics: null | { total: number; succeeded: number; failed: number; skipped: number; correct: number; accuracy: number | null; format_failures: number; latency_ms_mean: number | null; input_tokens: number | null; output_tokens: number | null; by_skill: Record<string, Record<string, number | null>>; by_model: Record<string, Record<string, number | null>> };
  error_summary: Array<{ type: string; message: string }>;
}
export interface ExperimentOutcome {
  run_id: string; task_id: string; provider: string; model: string;
  status: "succeeded" | "failed" | "skipped_budget"; raw_response: string | null;
  normalized_answer: unknown; correct: boolean | null; format_failure: boolean;
  latency_ms: number | null; input_tokens: number | null; output_tokens: number | null;
  estimated_cost_usd: number | null; actual_cost_usd: number | null;
  error_type: string | null; error_message: string | null;
  retry: { attempts: number; retries: number; retryable_errors: string[] }; cached: boolean;
}
export interface ExperimentEstimate {
  selected_task_count: number; per_model: Array<{ provider: string; model: string; task_count: number; cached_hits: number; uncached_calls: number; estimated_usd: number }>;
  total_estimated_usd: number; requested_budget_usd: number; within_budget: boolean; estimate_is_guaranteed: false;
  cost_assumptions?: { groq: null | { basis: string; input_usd_per_million_tokens: number; output_usd_per_million_tokens: number; text_token_upper_bound: string; image_input_tokens_per_task: number; images_per_task: number; max_completion_tokens: number; actual_cost_requires_usage: boolean } };
}
export interface ExperimentRunDetail { run: ExperimentRun; outcomes: ExperimentOutcome[] }
export interface ExperimentRunList { total: number; limit: number; offset: number; items: ExperimentRun[] }
