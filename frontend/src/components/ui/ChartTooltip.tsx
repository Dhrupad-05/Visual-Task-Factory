import { Tooltip as RechartsTooltip } from "recharts";

/** Shared dark/light tooltip and active cursor styling for every Recharts graph. */
export function ChartTooltip() {
  return (
    <RechartsTooltip
      cursor={{
        fill: "rgba(242, 163, 58, 0.10)",
        stroke: "rgba(242, 163, 58, 0.38)",
        strokeWidth: 1,
      }}
      contentStyle={{
        backgroundColor: "var(--vtf-surface-elevated)",
        border: "1px solid var(--vtf-hairline)",
        borderRadius: "14px",
        color: "var(--vtf-ink)",
        fontFamily: "JetBrains Mono",
        fontSize: "12px",
      }}
      labelStyle={{ color: "var(--vtf-ink)", marginBottom: 4 }}
      itemStyle={{ color: "var(--vtf-ink)", paddingTop: 2 }}
      wrapperStyle={{ zIndex: 20 }}
    />
  );
}
