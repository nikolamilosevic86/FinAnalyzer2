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
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { DataTableFallback, type FallbackPoint } from "./DataTableFallback";
import { ChartSkeleton } from "./ChartSkeleton";
import { HowToRead } from "./HowToRead";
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
  const reducedMotion =
    typeof window !== "undefined" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  return (
    <section
      aria-label={title}
      className="rounded-large border-1 border-default-200 bg-content1 p-4 shadow-small"
    >
      <header className="mb-2 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h3 className="text-medium font-medium">{title}</h3>
          {asOf && (
            <span className="rounded-small bg-default-100 px-2 py-0.5 text-tiny text-default-500">
              as of {asOf}
            </span>
          )}
        </div>
        {howToRead && <HowToRead text={howToRead} />}
      </header>

      {isLoading ? (
        <ChartSkeleton />
      ) : error ? (
        <div
          role="alert"
          className="flex h-64 w-full flex-col items-center justify-center gap-2 rounded-medium bg-warning-50 text-warning-700"
        >
          <p className="text-small">{error}</p>
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="rounded-small border-1 border-warning-500 px-3 py-1 text-small hover:bg-warning-100"
            >
              Retry
            </button>
          )}
        </div>
      ) : !points || points.length === 0 ? (
        <div className="flex h-64 w-full items-center justify-center rounded-medium bg-default-50">
          <p className="text-small text-default-500">
            No data available for this chart yet.
          </p>
        </div>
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
              <LineChart data={lttbDownsample(points, maxPoints, yKey)}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--heroui-default-200)" />
                <XAxis dataKey={xKey} tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Line
                  type="monotone"
                  dataKey={yKey}
                  stroke="var(--heroui-primary-500)"
                  dot={false}
                  isAnimationActive={!reducedMotion}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
          <DataTableFallback caption={title} points={points} xKey={xKey} yKey={yKey} />
        </>
      )}
    </section>
  );
}
