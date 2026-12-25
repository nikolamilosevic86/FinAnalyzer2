/**
 * PriceChart — company price history with SMA overlays + sentiment
 * toggle (P5.4, design §4.3 section 1).
 *
 * Area = adjusted close; SMA50/SMA200 overlays; volume bars; optional
 * sentiment overlay (daily mean on a secondary axis). Crosshair tooltip
 * shows date/close/SMA/volume. The sr-only table exposes the underlying
 * points; the sentiment toggle is a labeled switch, never color-only.
 */
import { ChartLine } from "@gravity-ui/icons";
import { useMemo, useState } from "react";
import {
  Area,
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import { useCompanyPrices, type PriceWindow } from "../../hooks/useCompany";
import { useSentimentSeries } from "../../hooks/useNews";
import { HELP } from "../../content/help";
import { smaSeries } from "../../lib/sma";
import { lttbDownsample } from "../charts/downsample";
import {
  formatCurrency,
  formatDeltaPercent,
  formatIsoDate,
} from "../../lib/format";
import { ChartTooltip } from "../charts/ChartTooltip";
import {
  AXIS_PROPS,
  GRID_PROPS,
  prefersReducedMotion,
} from "../charts/chartTheme";
import { ChartSkeleton } from "../charts/ChartSkeleton";
import { EmptyState } from "../ui/EmptyState";
import { SectionCard } from "../ui/SectionCard";
import { Segmented } from "../ui/Segmented";
import { ToggleSwitch } from "../ui/ToggleSwitch";

interface PriceChartProps {
  ticker: string;
  currency: string;
}

type SeriesRow = {
  date: string;
  close: number;
  sma50: number | null;
  sma200: number | null;
  volume: number;
  sentiment: number | null;
};

type Range = "1M" | "3M" | "6M" | "1Y" | "5Y" | "10Y";
const RANGE_DAYS: Record<Range, number> = {
  "1M": 31,
  "3M": 92,
  "6M": 183,
  "1Y": 366,
  "5Y": 1826,
  "10Y": 3653,
};
/** Smallest API window that covers each range (short ranges share 1Y). */
const FETCH_DAYS: Record<Range, PriceWindow> = {
  "1M": 365,
  "3M": 365,
  "6M": 365,
  "1Y": 365,
  "5Y": 1825,
  "10Y": 3650,
};
const RANGES = (Object.keys(RANGE_DAYS) as Range[]).map((value) => ({
  value,
  label: value,
}));
/** Most points handed to the chart; longer series are LTTB-thinned. */
const MAX_CHART_POINTS = 700;
/** Most rows in the screen-reader table. */
const MAX_TABLE_ROWS = 250;
/** Ranges at or beyond this many days label the x-axis with the year. */
const YEAR_TICK_MIN_DAYS = 1800;
/** Data spanning less than this share of the range counts as partial. */
const FULL_COVERAGE_SHARE = 0.95;
const MS_PER_DAY = 86_400_000;
const DAYS_PER_MONTH = 30.44;
const DAYS_PER_YEAR = 365.25;

/** Human-readable length of a history span ("4 months", "2.2 years"). */
function describeSpan(days: number): string {
  if (days < DAYS_PER_YEAR) {
    const months = Math.max(1, Math.round(days / DAYS_PER_MONTH));
    return `${months} ${months === 1 ? "month" : "months"}`;
  }
  const years = Math.round((days / DAYS_PER_YEAR) * 10) / 10;
  return `${years} ${years === 1 ? "year" : "years"}`;
}

function compactVolume(value: number): string {
  return new Intl.NumberFormat("en-US", {
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(value);
}

/**
 * The price chart panel: SMA overlays, sentiment toggle, sr-only table.
 */
export function PriceChart({ ticker, currency }: PriceChartProps) {
  const [showSentiment, setShowSentiment] = useState(false);
  const [range, setRange] = useState<Range>("1Y");
  const prices = useCompanyPrices(ticker, FETCH_DAYS[range]);
  const sentiment = useSentimentSeries(ticker, 365);
  const animate = !prefersReducedMotion();

  const rows = useMemo<SeriesRow[]>(() => {
    const bars = prices.data?.bars ?? [];
    const closes = bars.map((bar) => bar.adj_close);
    const sma50 = smaSeries(closes, 50);
    const sma200 = smaSeries(closes, 200);
    const sentimentByDay = new Map(
      (sentiment.data?.points ?? []).map((point) => [
        point.date,
        point.mean_sentiment,
      ]),
    );
    return bars.map((bar, index) => ({
      date: bar.date,
      close: bar.adj_close,
      sma50: sma50[index] ?? null,
      sma200: sma200[index] ?? null,
      volume: bar.volume,
      sentiment: sentimentByDay.get(bar.date) ?? null,
    }));
  }, [prices.data, sentiment.data]);

  const visible = useMemo(() => {
    const last = rows.at(-1);
    if (!last) return rows;
    const cutoff = new Date(last.date);
    cutoff.setUTCDate(cutoff.getUTCDate() - RANGE_DAYS[range]);
    const iso = cutoff.toISOString().slice(0, 10);
    const sliced = rows.filter((row) => row.date >= iso);
    return sliced.length >= 2 ? sliced : rows;
  }, [rows, range]);

  const chartData = useMemo(
    () => lttbDownsample(visible, MAX_CHART_POINTS, "close"),
    [visible],
  );
  const tableRows = useMemo(() => visible.slice(-MAX_TABLE_ROWS), [visible]);

  if (prices.isError) {
    return (
      <PanelErrorCard
        message="Could not load price history for this company."
        correlationId=""
        onRetry={() => void prices.refetch()}
      />
    );
  }

  const asOf = prices.data?.bars.at(-1)?.date ?? null;
  const first = visible[0];
  const last = visible.at(-1);
  const change = first && last ? last.close - first.close : 0;
  const changePct = first && last && first.close ? change / first.close : 0;
  const up = change >= 0;
  const stroke = up ? "var(--success)" : "var(--danger)";
  const maxVolume = Math.max(1, ...chartData.map((r) => r.volume));
  const spanDays =
    rows.length >= 2 && rows[0] && rows.at(-1)
      ? (Date.parse(rows.at(-1)?.date ?? "") - Date.parse(rows[0].date)) /
        MS_PER_DAY
      : 0;
  const isPartial =
    !prices.isPlaceholderData &&
    rows.length > 0 &&
    Number.isFinite(spanDays) &&
    spanDays < RANGE_DAYS[range] * FULL_COVERAGE_SHARE;

  return (
    <section aria-label={`Price history for ${ticker}`} className="h-full">
      <SectionCard
        title="Price history"
        as="h3"
        icon={<ChartLine className="size-4.5" />}
        asOf={asOf}
        help={HELP.priceChartCompany}
        className="h-full"
      >
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          {last ? (
            <div className="flex items-baseline gap-2">
              <span className="num text-xl font-semibold">
                {formatCurrency(last.close, currency)}
              </span>
              <span
                className={`num text-sm font-semibold ${up ? "text-success" : "text-danger"}`}
              >
                {formatDeltaPercent(changePct)}{" "}
                <span className="text-muted font-normal">· {range}</span>
              </span>
            </div>
          ) : (
            <span />
          )}
          <div className="flex flex-wrap items-center gap-3">
            <ToggleSwitch
              checked={showSentiment}
              onChange={setShowSentiment}
              aria-label="Show sentiment overlay"
              label="Sentiment overlay"
            />
            <Segmented
              aria-label="Price range"
              value={range}
              options={RANGES}
              onChange={setRange}
            />
          </div>
        </div>

        {prices.isLoading ? (
          <div data-testid="price-chart-skeleton">
            <ChartSkeleton height={288} />
          </div>
        ) : rows.length === 0 ? (
          <EmptyState height={288}>No price data available yet.</EmptyState>
        ) : (
          <>
            <div
              role="img"
              aria-label={`Adjusted close price for ${ticker} with 50- and 200-day moving averages${
                showSentiment ? " and daily sentiment overlay" : ""
              }`}
              data-points={chartData.length}
              className="h-72 w-full"
            >
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart
                  data={chartData}
                  margin={{
                    top: 8,
                    right: showSentiment ? 0 : 8,
                    bottom: 0,
                    left: -4,
                  }}
                >
                  <defs>
                    <linearGradient
                      id={`price-fill-${ticker}`}
                      x1="0"
                      y1="0"
                      x2="0"
                      y2="1"
                    >
                      <stop offset="0%" stopColor={stroke} stopOpacity={0.28} />
                      <stop offset="100%" stopColor={stroke} stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid {...GRID_PROPS} />
                  <XAxis
                    dataKey="date"
                    {...AXIS_PROPS}
                    minTickGap={40}
                    tickFormatter={(d: string) =>
                      formatIsoDate(d, {
                        month: "short",
                        day: range === "1M" ? "numeric" : undefined,
                        year:
                          RANGE_DAYS[range] >= YEAR_TICK_MIN_DAYS
                            ? "numeric"
                            : undefined,
                      })
                    }
                  />
                  <YAxis
                    yAxisId="price"
                    {...AXIS_PROPS}
                    width={48}
                    domain={["auto", "auto"]}
                    tickFormatter={(value: number) => value.toFixed(0)}
                  />
                  <YAxis yAxisId="volume" hide domain={[0, maxVolume * 4]} />
                  {showSentiment && (
                    <YAxis
                      yAxisId="sentiment"
                      orientation="right"
                      {...AXIS_PROPS}
                      width={32}
                      domain={[-1, 1]}
                    />
                  )}
                  <Tooltip
                    cursor={{ stroke: "var(--muted)", strokeDasharray: "4 4" }}
                    content={
                      <ChartTooltip
                        labelFormatter={(label) =>
                          formatIsoDate(String(label), { dateStyle: "medium" })
                        }
                        valueFormatter={(value, entry) =>
                          typeof value !== "number"
                            ? String(value)
                            : entry.dataKey === "volume"
                              ? compactVolume(value)
                              : entry.dataKey === "sentiment"
                                ? value.toFixed(2)
                                : formatCurrency(value, currency)
                        }
                      />
                    }
                  />
                  <Bar
                    yAxisId="volume"
                    dataKey="volume"
                    name="Volume"
                    fill="var(--muted)"
                    opacity={0.18}
                    isAnimationActive={false}
                  />
                  <Area
                    yAxisId="price"
                    type="monotone"
                    dataKey="close"
                    name={`Close (${currency})`}
                    stroke={stroke}
                    strokeWidth={2}
                    fill={`url(#price-fill-${ticker})`}
                    dot={false}
                    activeDot={{
                      r: 4,
                      strokeWidth: 2,
                      stroke: "var(--surface)",
                    }}
                    isAnimationActive={animate}
                  />
                  <Line
                    yAxisId="price"
                    type="monotone"
                    dataKey="sma50"
                    name="SMA50"
                    stroke="var(--chart-1)"
                    strokeWidth={1.5}
                    dot={false}
                    isAnimationActive={false}
                    connectNulls
                  />
                  <Line
                    yAxisId="price"
                    type="monotone"
                    dataKey="sma200"
                    name="SMA200"
                    stroke="var(--chart-3)"
                    strokeWidth={1.5}
                    strokeDasharray="5 4"
                    dot={false}
                    isAnimationActive={false}
                    connectNulls
                  />
                  {showSentiment && (
                    <Line
                      yAxisId="sentiment"
                      type="monotone"
                      dataKey="sentiment"
                      name="Sentiment"
                      stroke="var(--chart-6)"
                      strokeWidth={1.5}
                      dot={{ r: 2 }}
                      isAnimationActive={false}
                      connectNulls
                    />
                  )}
                </ComposedChart>
              </ResponsiveContainer>
            </div>
            <div
              className="text-muted mt-2 flex flex-wrap gap-4 text-xs"
              aria-hidden="true"
            >
              <span className="flex items-center gap-1.5">
                <span
                  className="h-0.5 w-4 rounded"
                  style={{ background: stroke }}
                />{" "}
                Close
              </span>
              <span className="flex items-center gap-1.5">
                <span
                  className="h-0.5 w-4 rounded"
                  style={{ background: "var(--chart-1)" }}
                />{" "}
                SMA 50
              </span>
              <span className="flex items-center gap-1.5">
                <span
                  className="h-0.5 w-4 rounded border-t-2 border-dashed"
                  style={{ borderColor: "var(--chart-3)" }}
                />{" "}
                SMA 200
              </span>
              {showSentiment && (
                <span className="flex items-center gap-1.5">
                  <span
                    className="h-0.5 w-4 rounded"
                    style={{ background: "var(--chart-6)" }}
                  />{" "}
                  Sentiment
                </span>
              )}
            </div>
            {isPartial && (
              <p className="text-muted mt-2 text-xs">
                {HELP.priceHistoryPartial.replace(
                  "{span}",
                  describeSpan(spanDays),
                )}
              </p>
            )}
            <table className="sr-only">
              <caption>
                Daily prices for {ticker}.
                {visible.length > MAX_TABLE_ROWS &&
                  ` ${HELP.priceTableCapped.replace("{count}", String(MAX_TABLE_ROWS))}`}
              </caption>
              <thead>
                <tr>
                  <th scope="col">Date</th>
                  <th scope="col">Close</th>
                  <th scope="col">SMA50</th>
                  <th scope="col">SMA200</th>
                  <th scope="col">Volume</th>
                </tr>
              </thead>
              <tbody>
                {tableRows.map((row) => (
                  <tr key={row.date}>
                    <td>{row.date}</td>
                    <td>{row.close.toFixed(2)}</td>
                    <td>{row.sma50 === null ? "N/A" : row.sma50.toFixed(2)}</td>
                    <td>
                      {row.sma200 === null ? "N/A" : row.sma200.toFixed(2)}
                    </td>
                    <td>{row.volume}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </SectionCard>
    </section>
  );
}
