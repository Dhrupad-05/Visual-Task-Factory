import type { ReactNode } from "react";

export type BadgeTone = "neutral" | "accent" | "correct" | "wrong" | "policy" | "model";

export interface BadgeProps {
  children: ReactNode;
  tone?: BadgeTone;
  className?: string;
}

const TONES: Record<BadgeTone, string> = {
  neutral: "bg-surface-elevated text-muted border-hairline",
  accent: "bg-accent-soft text-accent border-accent/40",
  correct: "bg-correct-soft text-correct border-correct/40",
  wrong: "bg-wrong-soft text-wrong border-wrong/40",
  policy: "bg-surface-elevated text-muted border-hairline border-dashed",
  model: "bg-accent-soft text-accent border-accent/50",
};

export function Badge({ children, tone = "neutral", className = "" }: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-sm border font-mono text-[11px] leading-5 tracking-wide ${TONES[tone]} ${className}`}
    >
      {children}
    </span>
  );
}
