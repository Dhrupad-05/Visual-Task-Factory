export interface CodeAnswerProps {
  value: unknown;
  label?: string;
  tone?: "default" | "accent" | "correct" | "wrong";
}

const TONES: Record<NonNullable<CodeAnswerProps["tone"]>, string> = {
  default: "text-ink border-hairline bg-surface-quiet",
  accent: "text-accent border-accent/40 bg-accent-soft",
  correct: "text-correct border-correct/40 bg-correct-soft",
  wrong: "text-wrong border-wrong/40 bg-wrong-soft",
};

export function CodeAnswer({ value, label, tone = "default" }: CodeAnswerProps) {
  const formatted =
    typeof value === "boolean"
      ? value
        ? "yes"
        : "no"
      : value === null || value === undefined
        ? "—"
        : typeof value === "object"
          ? JSON.stringify(value)
          : String(value);

  return (
    <span className={`inline-flex items-center gap-2 px-2.5 py-1 rounded-sm border font-mono text-xs ${TONES[tone]}`}>
      {label && <span className="text-[10px] uppercase tracking-wider opacity-75">{label}</span>}
      <span>{formatted}</span>
    </span>
  );
}
