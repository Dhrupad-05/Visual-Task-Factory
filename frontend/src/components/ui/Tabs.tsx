export interface TabItem<T extends string> {
  id: T;
  label: string;
  count?: number;
}

export interface TabsProps<T extends string> {
  items: Array<TabItem<T>>;
  activeId: T;
  onSelect: (id: T) => void;
  ariaLabel: string;
}

export function Tabs<T extends string>({ items, activeId, onSelect, ariaLabel }: TabsProps<T>) {
  return (
    <nav aria-label={ariaLabel} className="flex flex-wrap gap-1 border-b border-hairline pb-2">
      {items.map((item) => {
        const active = item.id === activeId;
        return (
          <button
            key={item.id}
            type="button"
            aria-current={active ? "page" : undefined}
            onClick={() => onSelect(item.id)}
            className={`px-3 py-1.5 rounded-sm text-xs sm:text-sm font-medium transition-all duration-fast ease-spring flex items-center gap-1.5 ${
              active
                ? "bg-accent-soft text-accent border border-accent/40"
                : "text-muted hover:text-ink hover:bg-surface border border-transparent"
            }`}
          >
            <span>{item.label}</span>
            {item.count !== undefined && (
              <span className="font-mono text-[11px] opacity-80">{item.count}</span>
            )}
          </button>
        );
      })}
    </nav>
  );
}
