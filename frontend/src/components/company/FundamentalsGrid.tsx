/**
 * FundamentalsGrid — metrics vs sector median (P5.4, design §4.3 §2).
 *
 * Every metric shows value, sector median, and a ▲/▼/● direction marker
 * with the delta percentage — never color-only. Missing metrics render
 * N/A with the API's reason.
 */
import type { MetricComparison } from "../../api/company";
import { HELP } from "../../content/help";
import { HowToRead } from "../charts/HowToRead";
import { formatCurrencyCompact, formatDeltaPercent } from "../../lib/format";

/** Metrics where a value below the sector median is the better position. */
const LOWER_IS_BETTER = new Set([
  "pe_ratio",
  "forward_pe",
  "pb_ratio",
  "ps_ratio",
]);

interface FundamentalsGridProps {
  metrics: MetricComparison[];
  currency: string;
  asOf: string | null;
}

/** The ▲/▼/● marker for one metric's position vs the median. */
function directionMarker(metric: MetricComparison): string {
  if (metric.delta === null || metric.sector_median === null) {
    return "—";
  }
  if (metric.delta > 0) return "▲";
  if (metric.delta < 0) return "▼";
  return "●";
}

/** Human-readable metric names. */
const METRIC_LABELS: Record<string, string> = {
  pe_ratio: "P/E",
  forward_pe: "Forward P/E",
  pb_ratio: "P/B",
  ps_ratio: "P/S",
  market_cap: "Market cap",
  dividend_yield: "Dividend yield",
};

export function FundamentalsGrid({ metrics, currency, asOf }: FundamentalsGridProps) {
  return (
    <section aria-label="Fundamentals versus sector" className="space-y-2">
      <header className="flex items-center gap-2">
        <h3 className="text-medium font-medium">Fundamentals vs sector</h3>
        {asOf && (
          <span className="rounded-small bg-default-100 px-2 py-0.5 text-tiny text-default-500">
            as of {asOf}
          </span>
        )}
        <HowToRead text={HELP.fundamentalsGrid} />
      </header>
      <table className="w-full border-collapse text-small">
        <caption className="sr-only">
          Company fundamentals compared with the sector median. {HELP.fundamentalsGrid}
        </caption>
        <thead>
          <tr className="border-b-1 border-default-200 text-left text-default-600">
            <th scope="col" className="p-2">Metric</th>
            <th scope="col" className="p-2">Company</th>
            <th scope="col" className="p-2">Sector median</th>
            <th scope="col" className="p-2">vs sector</th>
          </tr>
        </thead>
        <tbody>
          {metrics.map((metric) => {
            const label = METRIC_LABELS[metric.metric] ?? metric.metric;
            const isCurrencyMetric = metric.metric === "market_cap";
            const format = (value: number): string =>
              isCurrencyMetric
                ? formatCurrencyCompact(value, currency)
                : metric.metric === "dividend_yield"
                  ? `${(value * 100).toFixed(1)}%`
                  : value.toFixed(2);
            return (
              <tr key={metric.metric} className="border-b-1 border-default-100">
                <td data-testid={`metric-${metric.metric}`} className="p-2 font-medium">
                  {label}
                </td>
                <td className="p-2 tabular-nums">
                  {metric.value === null ? (
                    <span title={metric.reason ?? undefined}>N/A</span>
                  ) : (
                    format(metric.value)
                  )}
                </td>
                <td className="p-2 tabular-nums text-default-600">
                  {metric.sector_median === null ? "N/A" : format(metric.sector_median)}
                </td>
                <td className="p-2 tabular-nums">
                  {metric.delta_pct === null ? (
                    <span className="text-default-400">—</span>
                  ) : (
                    <span aria-label={`vs sector ${formatDeltaPercent(metric.delta_pct)}`}>
                      <span aria-hidden="true">{directionMarker(metric)} </span>
                      {formatDeltaPercent(metric.delta_pct)}
                    </span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="text-tiny text-default-500">
        ▲ above sector median · ▼ below · ● at median.{" "}
        {LOWER_IS_BETTER.size > 0 && "For valuation multiples, lower is usually better."}
      </p>
    </section>
  );
}
