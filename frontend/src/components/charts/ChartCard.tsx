/**
 * ChartCard — the standard chart chrome (P2.9, design §4.5.1).
 *
 * Five chrome elements on every chart: title, as-of chip, HowToRead help,
 * loading skeleton, and error state with [Retry]. Recharts is the only
 * chart dependency; colors come from theme tokens (no ad-hoc hex values);
 * the underlying points are always exposed via DataTableFallback.
 */
import { useId } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { SectionCard } from "../ui/SectionCard";
import { EmptyState } from "../ui/EmptyState";
import { InlineError } from "../ui/InlineError";
import { DataTableFallback, type FallbackPoint } from "./DataTableFallback";
import { ChartSkeleton } from "./ChartSkeleton";
import { ChartTooltip } from "./ChartTooltip";
import { AXIS_PROPS, GRID_PROPS, prefersReducedMotion } from "./chartTheme";
import { lttbDownsample } from "./downsample";

interface ChartCardProps {
  title: string;
  /** ISO date the data was last synced (null while loading). */
  asOf: string | null;
  /** Chart points; null = loading, [] = empty state. */
  points: FallbackPoint[] | null;
  xKey: string;
  yKey: string;
  /** Help copy from the central content module. */
  howToRead?: string;
  /** Accessible name for the chart region. */
  ariaLabel?: string;
  isLoading?: boolean;
  error?: string | null;
  onRetry?: () => void;
  /** Max rendered points (LTTB); full fidelity stays in the data table. */
  maxPoints?: number;
}

/**
 * The standard chart wrapper. Every chart in the app renders through this
 * component so chrome, a11y, and theming stay consistent.
 */
export function ChartCard({
  title,
  asOf,
  points,
  xKey,
  yKey,
  howToRead,
  ariaLabel,
  isLoading = false,
  error = null,
  onRetry,
  maxPoints = 400,
}: ChartCardProps) {
  const labelId = useId();
  const gradientId = `cc-${labelId.replace(/:/g, "")}`;
  const reducedMotion = prefersReducedMotion();

  return (
    <section aria-label={title}>
      <SectionCard title={title} as="h3" asOf={asOf} help={howToRead}>
        {isLoading ? (
          <ChartSkeleton />
        ) : error ? (
          <InlineError message={error} onRetry={onRetry} />
        ) : !points || points.length === 0 ? (
          <EmptyState>No data available for this chart yet.</EmptyState>
        ) : (
          <>
            <div
              role="img"
              aria-label={ariaLabel ?? title}
              aria-labelledby={ariaLabel ? undefined : labelId}
              data-reduced-motion={reducedMotion ? "true" : "false"}
            >
              <span id={labelId} className="sr-only">
                {title}
              </span>
              <ResponsiveContainer width="100%" height={256}>
                <AreaChart
                  data={lttbDownsample(points, maxPoints, yKey)}
                  margin={{ top: 8, right: 8, left: -8, bottom: 0 }}
                >
                  <defs>
                    <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
                      <stop
                        offset="0%"
                        stopColor="var(--accent)"
                        stopOpacity={0.35}
                      />
                      <stop
                        offset="100%"
                        stopColor="var(--accent)"
                        stopOpacity={0}
                      />
                    </linearGradient>
                  </defs>
                  <CartesianGrid {...GRID_PROPS} />
                  <XAxis dataKey={xKey} {...AXIS_PROPS} minTickGap={32} />
                  <YAxis {...AXIS_PROPS} width={48} domain={["auto", "auto"]} />
                  <Tooltip
                    content={<ChartTooltip />}
                    cursor={{ stroke: "var(--accent)", strokeDasharray: "4 4" }}
                  />
                  <Area
                    type="monotone"
                    dataKey={yKey}
                    stroke="var(--accent)"
                    strokeWidth={2}
                    fill={`url(#${gradientId})`}
                    isAnimationActive={!reducedMotion}
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
            <DataTableFallback
              caption={title}
              points={points}
              xKey={xKey}
              yKey={yKey}
            />
          </>
        )}
      </SectionCard>
    </section>
  );
}
