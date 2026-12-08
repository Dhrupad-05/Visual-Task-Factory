import type {
  EvalEntry,
  FailuresResponse,
  PairsResponse,
  ResultsResponse,
  TaskRecord,
  ValidationResponse,
} from "../api/types";

/** This module contains display-only synthetic metrics and examples. */
export const DEMO_DATA_LABEL =
  "Synthetic examples, not live model results.";

export const DEMO_EVALUATORS: Record<string, string> = {
  oracle: "Oracle",
  pixel_recovery: "Pixel Recovery",
  misconception_trap: "Misconception Trap",
  random_chance: "Random Chance",
};

const SKILLS = ["reading", "comparison", "relational", "multi_step", "trap_detection", "robustness"];
const TASKS_PER_SKILL = 40;
const EVALUATOR_COUNTS: Record<string, number[]> = {
  oracle: [40, 40, 40, 40, 40, 40],
  pixel_recovery: [35, 34, 32, 29, 30, 34],
  misconception_trap: [34, 31, 30, 25, 26, 24],
  random_chance: [12, 11, 10, 9, 9, 10],
};
const SEVERITY_WEIGHTED: Record<string, number> = {
  oracle: 1,
  pixel_recovery: 0.74,
  misconception_trap: 0.60,
  random_chance: 0.32,
};

function wilson(correct: number, total: number): [number, number] {
  const z = 1.96;
  const p = correct / total;
  const denominator = 1 + (z * z) / total;
  const center = (p + (z * z) / (2 * total)) / denominator;
  const margin = (z * Math.sqrt((p * (1 - p)) / total + (z * z) / (4 * total * total))) / denominator;
  return [Number(Math.max(0, center - margin).toFixed(4)), Number(Math.min(1, center + margin).toFixed(4))];
}

function buildPolicy(name: string, counts: number[]): EvalEntry {
  const correct = counts.reduce((sum, value) => sum + value, 0);
  const total = counts.length * TASKS_PER_SKILL;
  const [ci_low, ci_high] = wilson(correct, total);
  const by_skill = Object.fromEntries(
    SKILLS.map((skill, index) => {
      const count = counts[index];
      const [low, high] = wilson(count, TASKS_PER_SKILL);
      return [skill, {
        correct: count,
        total: TASKS_PER_SKILL,
        accuracy: count / TASKS_PER_SKILL,
        ci_low: low,
        ci_high: high,
      }];
    }),
  );
  return {
    name,
    kind: "policy",
    accuracy: correct / total,
    ci_low,
    ci_high,
    severity_weighted_accuracy: SEVERITY_WEIGHTED[name],
    format_failures: name === "oracle" ? 0 : name === "random_chance" ? 5 : 2,
    total,
    correct,
    by_skill,
  };
}

const knobValues: Record<string, Record<string, number[]>> = {
  noise: {
    oracle: [100, 100, 100], pixel_recovery: [88, 82, 62], misconception_trap: [80, 72, 52], random_chance: [28, 25, 21],
  },
  clutter: {
    oracle: [100, 100, 100], pixel_recovery: [88, 78, 66], misconception_trap: [80, 70, 49], random_chance: [27, 24, 21],
  },
  color_similarity: {
    oracle: [100, 100, 100], pixel_recovery: [88, 76, 59], misconception_trap: [79, 68, 46], random_chance: [26, 24, 22],
  },
  resolution: {
    oracle: [100, 100, 100], pixel_recovery: [87, 72, 44], misconception_trap: [78, 64, 40], random_chance: [27, 23, 19],
  },
  series_count: {
    oracle: [100, 100, 100], pixel_recovery: [87, 74, 58], misconception_trap: [79, 66, 51], random_chance: [27, 24, 21],
  },
};
const knobLevels: Record<string, string[]> = {
  noise: ["none", "light", "heavy"],
  clutter: ["none", "low", "high"],
  color_similarity: ["distinct", "medium", "high"],
  resolution: ["high", "medium", "low"],
  series_count: ["2", "3", "4"],
};

function buildCurves() {
  return Object.fromEntries(
    Object.keys(DEMO_EVALUATORS).map((evaluator) => [
      evaluator,
      Object.fromEntries(Object.entries(knobValues).map(([knob, valuesByEvaluator]) => [
        knob,
        Object.fromEntries(valuesByEvaluator[evaluator].map((accuracy, index) => {
          const total = 80;
          const correct = Math.round((accuracy / 100) * total);
          const [ci_low, ci_high] = wilson(correct, total);
          return [knobLevels[knob][index], { accuracy: correct / total, ci_low, ci_high, total }];
        })),
      ])),
    ]),
  );
}

const demoBreakpoints: ResultsResponse["breakpoints"] = {
  oracle: { noise: null, clutter: null, color_similarity: null, resolution: null, series_count: null },
  pixel_recovery: { noise: null, clutter: null, color_similarity: null, resolution: "low", series_count: null },
  misconception_trap: { noise: null, clutter: "high", color_similarity: "high", resolution: "low", series_count: null },
  random_chance: { noise: "none", clutter: "none", color_similarity: "distinct", resolution: "high", series_count: "2" },
};

export const DEMO_POLICY_RESULTS: EvalEntry[] = Object.entries(EVALUATOR_COUNTS).map(([name, counts]) => buildPolicy(name, counts));

export const DEMO_RESULTS: ResultsResponse = {
  policies: DEMO_POLICY_RESULTS,
  models: [],
  skill_model_matrix: [],
  degradation_curves: buildCurves(),
  breakpoints: demoBreakpoints,
  severity_sensitivity: [
    { numeric_scale: 0.5, distractor_penalty: 1, order: ["oracle", "pixel_recovery", "misconception_trap", "random_chance"] },
    { numeric_scale: 1, distractor_penalty: 1.5, order: ["oracle", "pixel_recovery", "misconception_trap", "random_chance"] },
    { numeric_scale: 1.5, distractor_penalty: 2, order: ["oracle", "pixel_recovery", "misconception_trap", "random_chance"] },
  ],
  note: "Illustrative reference-policy metrics only; no live model results are included.",
};

export type DemoFailureExample = FailuresResponse["examples"][number] & {
  explanation: string;
};

export type DemoFailures = Omit<FailuresResponse, "examples"> & { examples: DemoFailureExample[] };

export const DEMO_FAILURES: DemoFailures = {
  by_model: {
    oracle: { kind: "policy", wrong_total: 0, explained_count: 0, explained_rate: 1, counts: {} },
    pixel_recovery: {
      kind: "policy", wrong_total: 20, explained_count: 19, explained_rate: 0.95,
      counts: { wrong_series: 6, log_read_as_linear: 4, comparison_reversal: 3, distractor_confusion: 4, multi_step_failure: 2, other: 1 },
    },
    misconception_trap: {
      kind: "policy", wrong_total: 16, explained_count: 15, explained_rate: 15 / 16,
      counts: { wrong_series: 2, log_read_as_linear: 3, comparison_reversal: 2, distractor_confusion: 4, multi_step_failure: 4, other: 1 },
    },
    random_chance: {
      kind: "policy", wrong_total: 32, explained_count: 29, explained_rate: 29 / 32,
      counts: { wrong_series: 7, log_read_as_linear: 5, comparison_reversal: 5, distractor_confusion: 5, multi_step_failure: 7, other: 3 },
    },
  },
  examples: [
    {
      model: "pixel_recovery", kind: "policy", task_id: "scene-100-comparison",
      question: "Which series is highest at Q1?", image_url: "/sample/images/scene-100.png",
      reference_answer: "Series 2", raw_text: "Answer: Series 1", parsed: "Series 1",
      classification: "wrong_series", matched_distractor: "Series 1",
      explanation: "Illustrative prediction selects the other plotted series; the task’s checked-in reference answer remains Series 2.",
    },
    {
      model: "misconception_trap", kind: "policy", task_id: "pair-1-variant-reading",
      question: "What is the value of Series 1 at Q1?", image_url: "/sample/images/pair-1-variant.png",
      reference_answer: 36.05, raw_text: "Answer: 74.88", parsed: 74.88,
      classification: "log_read_as_linear", matched_distractor: 74.88,
      explanation: "Illustrative prediction uses the linear-scale distractor on the controlled logarithmic-axis variant.",
    },
    {
      model: "random_chance", kind: "policy", task_id: "scene-101-comparison",
      question: "Which series is highest at Q1?", image_url: "/sample/images/scene-101.png",
      reference_answer: "Series 1", raw_text: "Answer: Series 2", parsed: "Series 2",
      classification: "comparison_reversal", matched_distractor: "Series 2",
      explanation: "Illustrative response reverses the ranking shown in the checked-in sample task.",
    },
    {
      model: "pixel_recovery", kind: "policy", task_id: "pair-4-base-reading",
      question: "What is the value of Series 2 at Q4?", image_url: "/sample/images/pair-4-base.png",
      reference_answer: 94.07, raw_text: "Answer: 15.65", parsed: 15.65,
      classification: "distractor_confusion", matched_distractor: 15.65,
      explanation: "Illustrative response matches the wrong-series distractor rather than the target series value.",
    },
    {
      model: "misconception_trap", kind: "policy", task_id: "pair-2-base-multi_step",
      question: "By what percent did Series 1 change from Q1 to Q4?", image_url: "/sample/images/pair-2-base.png",
      reference_answer: 121.24, raw_text: "Answer: 507.56", parsed: 507.56,
      classification: "multi_step_failure", matched_distractor: 507.56,
      explanation: "Illustrative calculation follows the truncated-baseline distractor instead of comparing the two endpoint values.",
    },
  ],
  coverage: { pixel_recovery: 0.95, misconception_trap: 15 / 16, random_chance: 29 / 32 },
  collision_rate: 0.042,
};

function makeTask(args: {
  taskId: string; pairId: string; scene: string; image: string; skill: string; subskill: string;
  question: string; answer: number | string; chart: string; axis: string; variant?: boolean;
}): TaskRecord {
  return {
    task_id: args.taskId,
    image_path: `/sample/images/${args.image}`,
    image_url: `/sample/images/${args.image}`,
    scene_id: args.scene,
    skill: args.skill,
    subskill: args.subskill,
    question: args.question,
    answer_type: typeof args.answer === "number" ? "numeric" : "choice",
    choices: null,
    reference_answer: args.answer,
    tolerance: typeof args.answer === "number" ? 1.5 : null,
    difficulty: { level: "medium", chart_type: args.chart, axis_type: args.axis },
    validation: { passed: true },
    distractors: {},
    pair_id: args.pairId,
    variant_of: args.variant ? `${args.pairId}-base` : null,
    factor_changed: args.variant ? "controlled single-factor variant" : null,
    severity_params: { scale: 1 },
    chart_type: args.chart,
    axis_type: args.axis,
    difficulty_level: "medium",
  };
}

function pairOutcomes(
  base: boolean,
  variant: boolean,
  baseAnswer: number | string,
  variantAnswer: number | string,
  variantError: number | string = "Illustrative incorrect response",
): PairsResponse["items"][number]["outcomes"] {
  return {
    oracle: { base_correct: true, variant_correct: true, base_answer: baseAnswer, variant_answer: variantAnswer },
    pixel_recovery: { base_correct: true, variant_correct: true, base_answer: baseAnswer, variant_answer: variantAnswer },
    misconception_trap: { base_correct: base, variant_correct: variant, base_answer: baseAnswer, variant_answer: variant ? variantAnswer : variantError },
    random_chance: { base_correct: false, variant_correct: false, base_answer: "Illustrative", variant_answer: "Illustrative" },
  };
}

export type DemoPair = PairsResponse["items"][number] & {
  chart_family: string;
  skill: string;
  original_question: string;
  modified_question: string;
  change_summary: string;
  usefulness_explanation: string;
};

export type DemoPairs = Omit<PairsResponse, "items"> & { items: DemoPair[] };

const pairDefinitions: DemoPair[] = [
  {
    pair_id: "pair-1", factor_changed: "axis_type", chart_family: "line", skill: "reading",
    original_question: "What is the value of Series 1 at Q1?", modified_question: "What is the value of Series 1 at Q1?",
    change_summary: "Only the y-axis scale changes from linear to logarithmic.",
    usefulness_explanation: "Holding the question and underlying values constant isolates whether axis interpretation changes the read.",
    base_task: makeTask({ taskId: "pair-1-base-reading", pairId: "pair-1", scene: "pair-1-base", image: "pair-1-base.png", skill: "reading", subskill: "exact_value", question: "What is the value of Series 1 at Q1?", answer: 36.05, chart: "line", axis: "linear" }),
    variant_task: makeTask({ taskId: "pair-1-variant-reading", pairId: "pair-1", scene: "pair-1-variant", image: "pair-1-variant.png", skill: "reading", subskill: "exact_value", question: "What is the value of Series 1 at Q1?", answer: 36.05, chart: "line", axis: "log", variant: true }),
    outcomes: pairOutcomes(true, false, 36.05, 36.05, 74.88),
  },
  {
    pair_id: "pair-2", factor_changed: "baseline", chart_family: "bar", skill: "multi_step",
    original_question: "By what percent did Series 1 change from Q1 to Q4?", modified_question: "By what percent did Series 1 change from Q1 to Q4?",
    change_summary: "Only the displayed y-axis baseline changes; the endpoints and prompt stay fixed.",
    usefulness_explanation: "This pair checks whether a baseline shift distorts a two-step percent-change calculation.",
    base_task: makeTask({ taskId: "pair-2-base-multi_step", pairId: "pair-2", scene: "pair-2-base", image: "pair-2-base.png", skill: "multi_step", subskill: "percent_change", question: "By what percent did Series 1 change from Q1 to Q4?", answer: 121.24, chart: "bar", axis: "linear" }),
    variant_task: makeTask({ taskId: "pair-2-variant-multi_step", pairId: "pair-2", scene: "pair-2-variant", image: "pair-2-variant.png", skill: "multi_step", subskill: "percent_change", question: "By what percent did Series 1 change from Q1 to Q4?", answer: 121.24, chart: "bar", axis: "linear", variant: true }),
    outcomes: pairOutcomes(true, false, 121.24, 121.24, 507.56),
  },
  {
    pair_id: "pair-3", factor_changed: "color_similarity", chart_family: "bar", skill: "reading",
    original_question: "What is the value of Series 1 at Q3?", modified_question: "What is the value of Series 1 at Q3?",
    change_summary: "Only the series colors become more similar; chart geometry and question stay fixed.",
    usefulness_explanation: "The pair isolates visual series discrimination from numeric reading and prompt interpretation.",
    base_task: makeTask({ taskId: "pair-3-base-reading", pairId: "pair-3", scene: "pair-3-base", image: "pair-3-base.png", skill: "reading", subskill: "exact_value", question: "What is the value of Series 1 at Q3?", answer: 85.92, chart: "bar", axis: "linear" }),
    variant_task: makeTask({ taskId: "pair-3-variant-reading", pairId: "pair-3", scene: "pair-3-variant", image: "pair-3-variant.png", skill: "reading", subskill: "exact_value", question: "What is the value of Series 1 at Q3?", answer: 85.92, chart: "bar", axis: "linear", variant: true }),
    outcomes: pairOutcomes(true, true, 85.92, 85.92),
  },
  {
    pair_id: "pair-4", factor_changed: "dual_axis", chart_family: "line", skill: "reading",
    original_question: "What is the value of Series 2 at Q4?", modified_question: "What is the value of Series 2 at Q4?",
    change_summary: "The variant adds a second axis while preserving the target series and question.",
    usefulness_explanation: "This pair probes axis-to-series binding without changing the question being answered.",
    base_task: makeTask({ taskId: "pair-4-base-reading", pairId: "pair-4", scene: "pair-4-base", image: "pair-4-base.png", skill: "reading", subskill: "exact_value", question: "What is the value of Series 2 at Q4?", answer: 94.07, chart: "line", axis: "linear" }),
    variant_task: makeTask({ taskId: "pair-4-variant-reading", pairId: "pair-4", scene: "pair-4-variant", image: "pair-4-variant.png", skill: "reading", subskill: "exact_value", question: "What is the value of Series 2 at Q4?", answer: 94.07, chart: "line", axis: "dual_axis", variant: true }),
    outcomes: pairOutcomes(true, true, 94.07, 94.07),
  },
];

function pairSummary(items: DemoPair[]): PairsResponse["summary"] {
  const summary: PairsResponse["summary"] = {};
  for (const evaluator of Object.keys(DEMO_EVALUATORS)) {
    const byFactor: Record<string, { pairs: number; flip_rate: number; accuracy_delta: number }> = {};
    for (const item of items) {
      const outcome = item.outcomes?.[evaluator];
      if (!outcome) continue;
      const stat = byFactor[item.factor_changed] ?? { pairs: 0, flip_rate: 0, accuracy_delta: 0 };
      stat.pairs += 1;
      stat.flip_rate += outcome.base_correct !== outcome.variant_correct ? 1 : 0;
      stat.accuracy_delta += Number(outcome.variant_correct) - Number(outcome.base_correct);
      byFactor[item.factor_changed] = stat;
    }
    for (const value of Object.values(byFactor)) {
      value.flip_rate /= value.pairs;
      value.accuracy_delta /= value.pairs;
    }
    summary[DEMO_EVALUATORS[evaluator]] = byFactor;
  }
  return summary;
}

export const DEMO_PAIRS: DemoPairs = { summary: pairSummary(pairDefinitions), items: pairDefinitions };

export const DEMO_VALIDATION_TEXT_BASELINE: ValidationResponse["text_only_baseline"] = {
  reading: { accuracy: 0.16, chance: 0.25, total: 40 },
  comparison: { accuracy: 0.21, chance: 0.25, total: 40 },
  relational: { accuracy: 0.18, chance: 0.25, total: 40 },
  multi_step: { accuracy: 0.13, chance: 0.25, total: 40 },
  trap_detection: { accuracy: 0.11, chance: 0.25, total: 40 },
  robustness: { accuracy: 0.19, chance: 0.25, total: 40 },
};

export const DEMO_DECISION_CONTEXT = {
  gatePercent: 70,
  scenarios: [
    { domain: "Finance dashboard", trap: "logarithmic axis", explanation: "Hypothetical: a scale-reading error could change a reserve estimate. This example illustrates a possible analysis path, not a real incident." },
    { domain: "Clinical quality chart", trap: "truncated baseline", explanation: "Hypothetical: a baseline shift could change how a small rate difference is interpreted. This example is not a clinical finding." },
    { domain: "Operations dashboard", trap: "dual-axis confusion", explanation: "Hypothetical: mixing series and axes could change an alert review. This example does not assert a real SLA impact." },
  ],
};
