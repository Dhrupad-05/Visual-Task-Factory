import type { ReactNode } from "react";

export interface DataColumn<T> {
  key: string;
  header: string;
  align?: "left" | "right";
  render: (row: T) => ReactNode;
}

export interface DataTableProps<T> {
  columns: Array<DataColumn<T>>;
  rows: T[];
  rowKey: (row: T, index: number) => string;
  onRowClick?: (row: T) => void;
  emptyText?: string;
}

export function DataTable<T>({
  columns,
  rows,
  rowKey,
  onRowClick,
  emptyText = "No records available.",
}: DataTableProps<T>) {
  if (rows.length === 0) {
    return (
      <div className="p-6 rounded-md bg-surface border border-hairline-subtle text-sm text-muted">
        {emptyText}
      </div>
    );
  }

  return (
    <div className="overflow-x-auto rounded-md border border-hairline bg-surface">
      <table className="w-full text-left border-collapse text-sm">
        <thead>
          <tr className="border-b border-hairline bg-surface-quiet">
            {columns.map((col) => (
              <th
                key={col.key}
                className={`px-4 py-3 text-[11px] uppercase tracking-[0.09em] text-muted font-medium ${
                  col.align === "right" ? "text-right" : "text-left"
                }`}
              >
                {col.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-hairline-subtle">
          {rows.map((row, idx) => (
            <tr
              key={rowKey(row, idx)}
              onClick={onRowClick ? () => onRowClick(row) : undefined}
              className={
                onRowClick
                  ? "cursor-pointer hover:bg-surface-elevated transition-colors duration-fast"
                  : "hover:bg-surface-elevated/50 transition-colors duration-fast"
              }
            >
              {columns.map((col) => (
                <td
                  key={col.key}
                  className={`px-4 py-3 align-middle ${col.align === "right" ? "text-right font-mono tabular-nums" : ""}`}
                >
                  {col.render(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
