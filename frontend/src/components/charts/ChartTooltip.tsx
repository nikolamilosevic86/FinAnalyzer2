/**
 * Themed Recharts tooltip: a floating HeroUI-style surface card.
 */
import type { ReactNode } from "react";

interface TooltipEntry {
  name?: string | number;
  value?: unknown;
  color?: string;
  dataKey?: unknown;
  payload?: Record<string, unknown>;
}

export interface ChartTooltipProps {
  active?: boolean;
  label?: unknown;
  payload?: readonly TooltipEntry[];
  labelFormatter?: (
    label: unknown,
    payload: readonly TooltipEntry[],
  ) => ReactNode;
  valueFormatter?: (value: unknown, entry: TooltipEntry) => ReactNode;
}

export function ChartTooltip({
  active,
  label,
  payload,
  labelFormatter,
  valueFormatter,
}: ChartTooltipProps) {
  if (!active || !payload || payload.length === 0) return null;
  const visible = payload.filter(
    (p) => p.value !== null && p.value !== undefined,
  );
  return (
    <div className="bg-overlay text-foreground border-border/60 min-w-40 rounded-xl border px-3 py-2 text-xs shadow-lg">
      {label !== undefined && label !== null && label !== "" && (
        <div className="text-muted mb-1.5 font-medium">
          {labelFormatter ? labelFormatter(label, payload) : String(label)}
        </div>
      )}
      <div className="flex flex-col gap-1">
        {visible.map((entry, i) => (
          <div
            key={`${String(entry.dataKey ?? entry.name)}-${i}`}
            className="flex items-center justify-between gap-4"
          >
            <span className="flex items-center gap-1.5">
              <span
                className="size-2 rounded-full"
                style={{ background: entry.color ?? "var(--accent)" }}
              />
              <span className="text-muted">{entry.name}</span>
            </span>
            <span className="num font-semibold">
              {valueFormatter
                ? valueFormatter(entry.value, entry)
                : String(entry.value)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
