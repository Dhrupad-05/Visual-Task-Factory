export function Skeleton({ className = "h-24 w-full" }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={`rounded-md bg-surface-elevated border border-hairline-subtle animate-pulse ${className}`}
    />
  );
}
