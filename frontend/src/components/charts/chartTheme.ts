/**
 * Chart theme helpers: shared Recharts axis/grid props and color scales,
 * all expressed as HeroUI theme CSS variables (no raw hex values).
 * Kept out of component files so react-refresh can hot-reload cleanly.
 */

/** Shared axis/grid props so every chart looks the same. */
export const AXIS_PROPS = {
  tickLine: false,
  axisLine: false,
  tick: { fill: "var(--muted)", fontSize: 11 },
} as const;

export const GRID_PROPS = {
  strokeDasharray: "3 6",
  stroke: "var(--chart-grid)",
  vertical: false,
} as const;

export const CHART_COLORS = [
  "var(--chart-1)",
  "var(--chart-2)",
  "var(--chart-3)",
  "var(--chart-4)",
  "var(--chart-5)",
  "var(--chart-6)",
];

export function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/** Grade → chip tone (HeroUI semantic tokens, not raw colors). */
export const GRADE_TONE: Record<string, string> = {
  A: "bg-success-soft text-success-soft-foreground ring-success/30",
  B: "bg-accent-soft text-accent-soft-foreground ring-accent/30",
  C: "bg-warning-soft text-warning-soft-foreground ring-warning/30",
  D: "bg-warning-soft text-warning-soft-foreground ring-warning/40",
  E: "bg-danger-soft text-danger-soft-foreground ring-danger/30",
};

/** Grade → chart color (CSS var) used by bars, rings and donuts. */
export const GRADE_COLOR: Record<"A" | "B" | "C" | "D" | "E", string> &
  Record<string, string | undefined> = {
  A: "var(--success)",
  B: "var(--accent)",
  C: "var(--warning)",
  D: "var(--chart-3)",
  E: "var(--danger)",
};

/**
 * One theme-token color per series so overlapping polygons are
 * distinguishable (the chart's whole purpose is comparison). Indexed by
 * row position — stable for a given comparison set.
 */
export const SERIES_COLORS = [
  "var(--chart-1)",
  "var(--chart-2)",
  "var(--chart-3)",
  "var(--chart-4)",
];
