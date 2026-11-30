import type { ReactNode } from "react";

export interface EmptyStateProps {
  title: string;
  description: string;
  action?: ReactNode;
}

export function EmptyState({ title, description, action }: EmptyStateProps) {
  return (
    <div className="p-8 rounded-md bg-surface border border-hairline border-dashed text-center max-w-2xl mx-auto">
      <h3 className="font-serif text-2xl text-ink">{title}</h3>
      <p className="text-sm text-muted mt-2 leading-relaxed">{description}</p>
      {action && <div className="mt-4 flex justify-center">{action}</div>}
    </div>
  );
}
