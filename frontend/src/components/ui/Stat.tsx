import { useEffect, useState } from "react";

export interface StatProps {
  label: string;
  value: number | string;
  unit?: string;
  hint?: string;
  tone?: "default" | "accent" | "correct" | "wrong";
  decimals?: number;
}

function useCountUp(target: number, durationMs = 240): number {
  const [display, setDisplay] = useState(target);

  useEffect(() => {
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduced || !Number.isFinite(target)) {
      setDisplay(target);
      return;
    }
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const progress = Math.min(1, (now - start) / durationMs);
      const eased = 1 - Math.pow(1 - progress, 3);
      setDisplay(target * eased);
      if (progress < 1) {
        frame = requestAnimationFrame(tick);
      } else {
        setDisplay(target);
      }
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [target, durationMs]);

  return display;
}

const TONE_CLASS: Record<NonNullable<StatProps["tone"]>, string> = {
  default: "text-ink",
  accent: "text-accent",
  correct: "text-correct",
  wrong: "text-wrong",
};

export function Stat({
  label,
  value,
  unit,
  hint,
  tone = "default",
  decimals = 0,
}: StatProps) {
  const isNum = typeof value === "number" && Number.isFinite(value);
  const animated = useCountUp(isNum ? value : 0);
  const formatted = isNum
    ? decimals > 0
      ? animated.toFixed(decimals)
      : Math.round(animated).toLocaleString()
    : value;

  return (
    <div className="p-4 sm:p-5 rounded-md bg-surface border border-hairline-subtle">
      <div className="text-[11px] uppercase tracking-[0.1em] text-muted font-medium">{label}</div>
      <div className={`font-mono text-2xl sm:text-3xl font-medium mt-2 tabular-nums ${TONE_CLASS[tone]}`}>
        {formatted}
        {unit && <span className="text-sm text-muted ml-1">{unit}</span>}
      </div>
      {hint && <div className="text-xs text-muted mt-1.5 leading-snug">{hint}</div>}
    </div>
  );
}
