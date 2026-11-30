import type { HTMLAttributes, ReactNode } from "react";

export interface GlassPanelProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode;
  strong?: boolean;
  radius?: "sm" | "md" | "lg";
}

const RADIUS_CLASS: Record<NonNullable<GlassPanelProps["radius"]>, string> = {
  sm: "rounded-sm",
  md: "rounded-md",
  lg: "rounded-lg",
};

export function GlassPanel({
  children,
  strong = false,
  radius = "md",
  className = "",
  ...rest
}: GlassPanelProps) {
  return (
    <div
      className={`${strong ? "vtf-glass-strong" : "vtf-glass"} ${RADIUS_CLASS[radius]} transition-all duration-base ease-spring ${className}`}
      {...rest}
    >
      {children}
    </div>
  );
}
