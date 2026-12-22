/**
 * Chart skeleton (P2.9): loading placeholder shown while data is pending.
 * Shimmer is disabled automatically under `prefers-reduced-motion`.
 */
import { Skeleton } from "@heroui/react";

const BARS = [38, 52, 44, 63, 58, 72, 66, 80, 74, 88, 70, 92];

export function ChartSkeleton({ height = 256 }: { height?: number }) {
  return (
    <div
      data-testid="chart-skeleton"
      aria-hidden="true"
      className="bg-surface-secondary/50 relative flex w-full items-end gap-2 overflow-hidden rounded-2xl p-4"
      style={{ height }}
    >
      {BARS.map((h, i) => (
        <Skeleton
          key={i}
          className="flex-1 rounded-md"
          style={{ height: `${h}%` }}
        />
      ))}
      <span className="sr-only">Loading chart…</span>
    </div>
  );
}
