import type { ReactNode } from "react";

export const ILLUSTRATIVE_DEMO_LABEL =
  "Illustrative demo data — synthetic examples, not live model results.";

export function IllustrativeDemoNotice({ children }: { children?: ReactNode }) {
  return (
    <div
      role="note"
      className="rounded-md border border-accent/35 bg-accent-soft px-4 py-3 text-xs leading-relaxed text-ink"
    >
      <span className="font-semibold text-accent">Illustrative demo data</span>
      <span> — {children ?? "synthetic examples, not live model results."}</span>
    </div>
  );
}

