/**
 * Friendly empty state used inside cards and chart areas.
 */
import { ChartLine } from "@gravity-ui/icons";
import type { ReactNode } from "react";

interface EmptyStateProps {
  children: ReactNode;
  icon?: ReactNode | undefined;
  height?: number;
}

export function EmptyState({ children, icon, height = 256 }: EmptyStateProps) {
  return (
    <div
      className="bg-surface-secondary/50 text-muted flex w-full flex-col items-center justify-center gap-3 rounded-2xl px-6 text-center"
      style={{ minHeight: height }}
    >
      <span className="bg-surface grid size-10 place-items-center rounded-full shadow-sm">
        {icon ?? <ChartLine className="size-5" />}
      </span>
      <div className="text-sm">{children}</div>
    </div>
  );
}
