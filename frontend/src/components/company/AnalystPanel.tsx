/**
 * AnalystPanel — consensus + rating distribution bar (P5.4, §4.3 §6).
 *
 * The five-bucket distribution renders as an interactive bar chart with
 * the exact counts listed (never color-only); low coverage (< 5
 * analysts) is flagged. The price-target range is drawn as a band.
 */
import { Persons } from "@gravity-ui/icons";
import { Chip, Skeleton } from "@heroui/react";
import {
  Bar,
  BarChart,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
} from "recharts";
import { HELP } from "../../content/help";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import { useCompanyAnalysts } from "../../hooks/useCompany";
import { formatCurrency } from "../../lib/format";
import { ChartTooltip } from "../charts/ChartTooltip";
import { AXIS_PROPS, prefersReducedMotion } from "../charts/chartTheme";
import { EmptyState } from "../ui/EmptyState";
import { SectionCard } from "../ui/SectionCard";

interface AnalystPanelProps {
  ticker: string;
  currency: string;
}

const BUCKETS = ["strong_buy", "buy", "hold", "sell", "strong_sell"] as const;

const BUCKET_LABELS: Record<(typeof BUCKETS)[number], string> = {
  strong_buy: "Strong buy",
  buy: "Buy",
  hold: "Hold",
  sell: "Sell",
  strong_sell: "Strong sell",
};

/** Bucket → theme color (CSS variables, not raw colors). */
const BUCKET_COLOR: Record<(typeof BUCKETS)[number], string> = {
  strong_buy: "var(--success)",
  buy: "color-mix(in oklch, var(--success) 55%, var(--surface))",
  hold: "var(--muted)",
  sell: "color-mix(in oklch, var(--danger) 55%, var(--surface))",
  strong_sell: "var(--danger)",
};

const CONSENSUS_COLOR: Record<
  string,
  "success" | "warning" | "danger" | "default"
> = {
  strong_buy: "success",
  buy: "success",
  hold: "warning",
  sell: "danger",
  strong_sell: "danger",
};

export function AnalystPanel({ ticker, currency }: AnalystPanelProps) {
  const query = useCompanyAnalysts(ticker);

  if (query.isError) {
    return (
      <PanelErrorCard
        message="Could not load analyst ratings."
        correlationId=""
        onRetry={() => void query.refetch()}
      />
    );
  }

  const data = query.data;
  const chartData = BUCKETS.map((bucket) => ({
    key: bucket,
    label: BUCKET_LABELS[bucket],
    count: data?.distribution?.[bucket] ?? 0,
  }));

  return (
    <section aria-label="Analyst consensus" className="h-full">
      <SectionCard
        title="Analyst consensus"
        as="h3"
        icon={<Persons className="size-4.5" />}
        asOf={data?.as_of ?? null}
        help={HELP.analystDistribution}
        className="h-full"
      >
        {query.isLoading ? (
          <Skeleton className="h-40 w-full rounded-2xl" />
        ) : !data ||
          (!data.consensus &&
            data.distribution === null &&
            data.mean_target === null &&
            data.analyst_count === null) ? (
          <EmptyState height={160} icon={<Persons className="size-5" />}>
            {data?.reason ?? "No analyst data available yet."}
          </EmptyState>
        ) : (
          <div className="flex flex-col gap-4">
            <div className="flex flex-wrap items-center gap-2">
              {data.consensus ? (
                <Chip
                  size="lg"
                  variant="soft"
                  color={
                    CONSENSUS_COLOR[
                      data.consensus.replace(/\s+/g, "_").toLowerCase()
                    ] ?? "default"
                  }
                >
                  <span className="font-semibold capitalize">
                    {data.consensus.replace(/_/g, " ")}
                  </span>
                </Chip>
              ) : (
                <span className="text-muted text-sm">
                  Consensus: N/A — not reported
                </span>
              )}
              {data.analyst_count !== null && (
                <span className="text-muted num text-sm">
                  {data.analyst_count} analysts
                  {data.analyst_count < 5 && (
                    <Chip
                      size="sm"
                      variant="soft"
                      color="warning"
                      className="ml-2"
                    >
                      low coverage
                    </Chip>
                  )}
                </span>
              )}
            </div>

            {data.mean_target !== null && (
              <div>
                <p className="num text-sm">
                  mean target {formatCurrency(data.mean_target, currency)}
                  {data.low_target !== null && data.high_target !== null && (
                    <span className="text-muted">
                      {" "}
                      ({formatCurrency(data.low_target, currency)} –{" "}
                      {formatCurrency(data.high_target, currency)})
                    </span>
                  )}
                </p>
                {data.low_target !== null &&
                  data.high_target !== null &&
                  data.high_target > data.low_target && (
                    <div className="mt-2" aria-hidden="true">
                      <div className="from-danger/40 via-warning/40 to-success/50 relative h-2 rounded-full bg-gradient-to-r">
                        <span
                          className="bg-foreground ring-surface absolute top-1/2 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2"
                          style={{
                            left: `${((data.mean_target - data.low_target) / (data.high_target - data.low_target)) * 100}%`,
                          }}
                        />
                      </div>
                      <div className="text-muted num mt-1 flex justify-between text-[10px]">
                        <span>low</span>
                        <span>mean</span>
                        <span>high</span>
                      </div>
                    </div>
                  )}
              </div>
            )}

            {data.distribution && (
              <div>
                <div
                  role="img"
                  aria-label={`Analyst rating distribution: ${BUCKETS.map(
                    (bucket) =>
                      `${BUCKET_LABELS[bucket]} ${data.distribution?.[bucket] ?? 0}`,
                  ).join(", ")}`}
                  className="h-36"
                >
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={chartData}
                      margin={{ top: 4, right: 0, left: 0, bottom: 0 }}
                    >
                      <XAxis
                        dataKey="label"
                        {...AXIS_PROPS}
                        interval={0}
                        tick={{ fill: "var(--muted)", fontSize: 10 }}
                      />
                      <Tooltip
                        cursor={{ fill: "var(--surface-secondary)", radius: 8 }}
                        content={
                          <ChartTooltip
                            valueFormatter={(v) => `${String(v)} analysts`}
                          />
                        }
                      />
                      <Bar
                        dataKey="count"
                        name="Ratings"
                        radius={[8, 8, 3, 3]}
                        isAnimationActive={!prefersReducedMotion()}
                      >
                        {chartData.map((d) => (
                          <Cell key={d.key} fill={BUCKET_COLOR[d.key]} />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
                <ul className="text-muted mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
                  {BUCKETS.map((bucket) => (
                    <li key={bucket} className="flex items-center gap-1.5">
                      <span
                        aria-hidden="true"
                        className="inline-block size-2 rounded-full"
                        style={{ background: BUCKET_COLOR[bucket] }}
                      />
                      <span>{BUCKET_LABELS[bucket]}:</span>{" "}
                      <span className="num text-foreground font-semibold">
                        {data.distribution?.[bucket] ?? 0}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </SectionCard>
    </section>
  );
}
