/**
 * Chart skeleton (P2.9): loading placeholder shown while data is pending.
 * Pure CSS shimmer — no animation when `prefers-reduced-motion` is set.
 */
export function ChartSkeleton() {
  return (
    <div
      data-testid="chart-skeleton"
      className="flex h-64 w-full items-center justify-center rounded-medium bg-default-100 motion-safe:animate-pulse"
      aria-hidden="true"
    >
      <span className="text-default-400 text-small">Loading chart…</span>
    </div>
  );
}
