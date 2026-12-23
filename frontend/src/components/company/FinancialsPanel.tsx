/**
 * FinancialsPanel — annual financial statements from SEC 10-K filings.
 *
 * An interactive chart (revenue vs net income bars, or the three margin
 * lines via a series toggle) plus a compact metrics × fiscal-year table.
 * Amounts are in the security's reporting currency; margins and ROE are
 * decimal fractions shown as 1-decimal percentages; missing values are
 * "N/A" (never 0 or blank). Historical figures, not a forecast.
 */
import { FileText } from "@gravity-ui/icons";
import { useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { FinancialPeriod } from "../../api/company";
import { HELP } from "../../content/help";
import { useFinancials } from "../../hooks/useCompany";
import {
  formatCurrency,
  formatCurrencyCompact,
  formatPercent,
} from "../../lib/format";
import { ChartSkeleton } from "../charts/ChartSkeleton";
import { ChartTooltip } from "../charts/ChartTooltip";
import { DataTableFallback } from "../charts/DataTableFallback";
import {
  AXIS_PROPS,
  GRID_PROPS,
  prefersReducedMotion,
} from "../charts/chartTheme";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import { EmptyState } from "../ui/EmptyState";
import { SectionCard } from "../ui/SectionCard";
import { Segmented } from "../ui/Segmented";

interface FinancialsPanelProps {
  ticker: string;
}

type ChartMode = "amounts" | "margins";
type MetricFormat = "currency" | "perShare" | "count" | "percent";
type NumericKey = {
  [K in keyof FinancialPeriod]: FinancialPeriod[K] extends number | null
    ? K
    : never;
}[keyof FinancialPeriod];

interface MetricRow {
  key: NumericKey;
  label: string;
  format: MetricFormat;
}

const METRIC_ROWS: readonly MetricRow[] = [
  { key: "revenue", label: "Revenue", format: "currency" },
  { key: "gross_profit", label: "Gross profit", format: "currency" },
  { key: "operating_income", label: "Operating income", format: "currency" },
  { key: "net_income", label: "Net income", format: "currency" },
  { key: "eps_diluted", label: "EPS (diluted)", format: "perShare" },
  {
    key: "operating_cash_flow",
    label: "Operating cash flow",
    format: "currency",
  },
  { key: "total_assets", label: "Total assets", format: "currency" },
  { key: "total_liabilities", label: "Total liabilities", format: "currency" },
  { key: "stockholders_equity", label: "Equity", format: "currency" },
  { key: "shares_outstanding", label: "Shares outstanding", format: "count" },
  { key: "gross_margin", label: "Gross margin", format: "percent" },
  { key: "operating_margin", label: "Operating margin", format: "percent" },
  { key: "net_margin", label: "Net margin", format: "percent" },
  { key: "roe", label: "ROE", format: "percent" },
];

interface ChartSeries {
  key: NumericKey;
  label: string;
  color: string;
}

const AMOUNT_SERIES: readonly ChartSeries[] = [
  { key: "revenue", label: "Revenue", color: "var(--chart-1)" },
  { key: "net_income", label: "Net income", color: "var(--chart-2)" },
];

const MARGIN_SERIES: readonly ChartSeries[] = [
  { key: "gross_margin", label: "Gross margin", color: "var(--chart-1)" },
  {
    key: "operating_margin",
    label: "Operating margin",
    color: "var(--chart-3)",
  },
  { key: "net_margin", label: "Net margin", color: "var(--chart-2)" },
];

const MODES = [
  { value: "amounts" as const, label: "Revenue & net income" },
  { value: "margins" as const, label: "Margins" },
];

const CHART_HEIGHT_PX = 256;

/** Compact share count (15_200_000_000 → "15.2B"). */
function formatCount(value: number): string {
  return new Intl.NumberFormat("en-US", {
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(value);
}

/**
 * Format one statement value for display.
 *
 * Args:
 *   value: The raw value (currency units, shares, or a decimal fraction).
 *   format: How the metric is expressed.
 *   currency: ISO 4217 reporting currency of the security.
 *
 * Returns:
 *   The display string; null → "N/A".
 */
function formatMetric(
  value: number | null,
  format: MetricFormat,
  currency: string,
): string {
  if (value === null) return "N/A";
  switch (format) {
    case "currency":
      return formatCurrencyCompact(value, currency);
    case "perShare":
      return formatCurrency(value, currency);
    case "count":
      return formatCount(value);
    case "percent":
      return formatPercent(value);
  }
}

/**
 * The financial statements panel for one company.
 */
export function FinancialsPanel({ ticker }: FinancialsPanelProps) {
  const query = useFinancials(ticker);
  const [mode, setMode] = useState<ChartMode>("amounts");
  const animate = !prefersReducedMotion();

  // The API returns newest-first; charts and columns read oldest → newest.
  const periods = useMemo(
    () => [...(query.data?.periods ?? [])].reverse(),
    [query.data],
  );

  if (query.isError) {
    return (
      <PanelErrorCard
        message="Could not load financial statements for this company."
        correlationId={
          (query.error as { correlationId?: string }).correlationId ?? ""
        }
        onRetry={() => void query.refetch()}
      />
    );
  }

  const currency = query.data?.currency ?? "USD";
  const latest = periods.at(-1) ?? null;
  const series = mode === "amounts" ? AMOUNT_SERIES : MARGIN_SERIES;
  const seriesFormat: MetricFormat =
    mode === "amounts" ? "currency" : "percent";
  const chartLabel =
    mode === "amounts"
      ? `Revenue and net income per fiscal year for ${ticker} (${currency})`
      : `Gross, operating and net margin per fiscal year for ${ticker}`;
  const chartData = periods.map((period) => ({
    period: period.period,
    ...Object.fromEntries(series.map((s) => [s.key, period[s.key]])),
  }));

  const tooltip = (
    <ChartTooltip
      valueFormatter={(value) =>
        typeof value === "number"
          ? formatMetric(value, seriesFormat, currency)
          : "N/A"
      }
    />
  );
  const yAxis = (
    <YAxis
      {...AXIS_PROPS}
      width={64}
      tickFormatter={(value: number) =>
        formatMetric(value, seriesFormat, currency)
      }
    />
  );

  return (
    <section aria-label="Financial statements">
      <SectionCard
        title="Financial statements"
        as="h3"
        icon={<FileText className="size-4.5" />}
        asOf={latest?.period_end ?? null}
        help={HELP.financials}
        description="Annual 10-K figures · SEC EDGAR"
        actions={
          periods.length > 0 ? (
            <Segmented
              aria-label="Financials chart series"
              value={mode}
              options={MODES}
              onChange={setMode}
            />
          ) : undefined
        }
      >
        {query.isLoading ? (
          <div data-testid="financials-skeleton">
            <ChartSkeleton height={CHART_HEIGHT_PX} />
          </div>
        ) : periods.length === 0 ? (
          <EmptyState height={160} icon={<FileText className="size-5" />}>
            N/A — {query.data?.reason ?? "no financial statements available"}
          </EmptyState>
        ) : (
          <div className="flex flex-col gap-5">
            <div role="img" aria-label={chartLabel} className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                {mode === "amounts" ? (
                  <BarChart
                    data={chartData}
                    margin={{ top: 8, right: 8, left: 0, bottom: 0 }}
                  >
                    <CartesianGrid {...GRID_PROPS} />
                    <XAxis dataKey="period" {...AXIS_PROPS} />
                    {yAxis}
                    <Tooltip
                      cursor={{ fill: "var(--surface-secondary)", radius: 8 }}
                      content={tooltip}
                    />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                    {series.map((s) => (
                      <Bar
                        key={s.key}
                        dataKey={s.key}
                        name={s.label}
                        fill={s.color}
                        radius={[6, 6, 2, 2]}
                        isAnimationActive={animate}
                      />
                    ))}
                  </BarChart>
                ) : (
                  <LineChart
                    data={chartData}
                    margin={{ top: 8, right: 8, left: 0, bottom: 0 }}
                  >
                    <CartesianGrid {...GRID_PROPS} />
                    <XAxis dataKey="period" {...AXIS_PROPS} />
                    {yAxis}
                    <Tooltip
                      cursor={{
                        stroke: "var(--muted)",
                        strokeDasharray: "4 4",
                      }}
                      content={tooltip}
                    />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                    {series.map((s) => (
                      <Line
                        key={s.key}
                        type="monotone"
                        dataKey={s.key}
                        name={s.label}
                        stroke={s.color}
                        strokeWidth={2}
                        dot={{ r: 3 }}
                        connectNulls
                        isAnimationActive={animate}
                      />
                    ))}
                  </LineChart>
                )}
              </ResponsiveContainer>
            </div>
            {series.map((s) => (
              <DataTableFallback
                key={s.key}
                caption={`${chartLabel} — ${s.label}`}
                points={periods.map((period) => ({
                  period: period.period,
                  value: formatMetric(period[s.key], seriesFormat, currency),
                }))}
                xKey="period"
                yKey="value"
                xLabel="Fiscal year"
                yLabel={s.label}
              />
            ))}

            <div className="-mx-2 overflow-x-auto px-2">
              <table className="fa-table min-w-[560px]">
                <caption className="sr-only">
                  Financial statements for {ticker} ({currency})
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Metric</th>
                    {periods.map((period) => (
                      <th
                        key={period.period}
                        scope="col"
                        className="text-right"
                      >
                        {period.period}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {METRIC_ROWS.map((metric) => (
                    <tr key={metric.key}>
                      <th
                        scope="row"
                        className="text-muted text-left font-medium"
                      >
                        {metric.label}
                      </th>
                      {periods.map((period) => {
                        const value = period[metric.key];
                        return (
                          <td
                            key={period.period}
                            className={`num text-right ${value === null ? "text-muted" : ""}`}
                            {...(value === null
                              ? {
                                  title: `${metric.label} not reported for ${period.period}`,
                                }
                              : {})}
                          >
                            {formatMetric(value, metric.format, currency)}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </SectionCard>
    </section>
  );
}
