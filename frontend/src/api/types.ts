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
