/**
 * FundamentalsGrid — metrics vs sector median (P5.4, design §4.3 §2).
 *
 * Every metric shows value, sector median, and a ▲/▼/● direction marker
 * with the delta percentage — never color-only. Missing metrics render
 * N/A with the API's reason.
 */
import { LayoutCellsLarge } from "@gravity-ui/icons";
import { Tooltip } from "@heroui/react";
import type { MetricComparison } from "../../api/company";
import { HELP } from "../../content/help";
import {
  formatCurrency,
  formatCurrencyCompact,
  formatDeltaPercent,
  formatPercent,
} from "../../lib/format";
import { EmptyState } from "../ui/EmptyState";
import { SectionCard } from "../ui/SectionCard";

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
  eps_ttm: "EPS (TTM)",
};

/** Whether the company's position vs the median is favourable. */
function isFavourable(metric: MetricComparison): boolean | null {
  if (metric.delta === null || metric.delta === 0) return null;
  const above = metric.delta > 0;
  return LOWER_IS_BETTER.has(metric.metric) ? !above : above;
}

export function FundamentalsGrid({
  metrics,
  currency,
  asOf,
}: FundamentalsGridProps) {
  return (
    <section aria-label="Fundamentals versus sector" className="h-full">
      <SectionCard
        title="Fundamentals vs sector"
        as="h3"
        icon={<LayoutCellsLarge className="size-4.5" />}
        asOf={asOf}
        help={HELP.fundamentalsGrid}
        className="h-full"
      >
        {metrics.length === 0 ? (
          <EmptyState height={200}>No fundamentals reported yet.</EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="fa-table">
              <caption className="sr-only">
                Company fundamentals compared with the sector median.{" "}
                {HELP.fundamentalsGrid}
              </caption>
              <thead>
                <tr>
                  <th scope="col">Metric</th>
                  <th scope="col" className="text-right">
                    Company
                  </th>
                  <th scope="col" className="text-right">
                    Sector median
                  </th>
                  <th scope="col">vs sector</th>
                </tr>
              </thead>
              <tbody>
                {metrics.map((metric) => {
                  const label = METRIC_LABELS[metric.metric] ?? metric.metric;
                  const format = (value: number): string =>
                    metric.metric === "market_cap"
                      ? formatCurrencyCompact(value, currency)
                      : metric.metric === "eps_ttm"
                        ? formatCurrency(value, currency)
                        : metric.metric === "dividend_yield"
                          ? formatPercent(value)
                          : value.toFixed(2);
                  const good = isFavourable(metric);
                  const tone =
                    good === null
                      ? "bg-default text-muted"
                      : good
                        ? "bg-success-soft text-success-soft-foreground"
                        : "bg-danger-soft text-danger-soft-foreground";
                  const width =
                    metric.delta_pct === null
                      ? 0
                      : Math.min(50, Math.abs(metric.delta_pct) * 50);
                  return (
                    <tr key={metric.metric} className="fa-row-hover">
                      <td
                        data-testid={`metric-${metric.metric}`}
                        className="font-medium"
                      >
                        {label}
                      </td>
                      <td className="num text-right font-semibold">
                        {metric.value === null ? (
                          <Tooltip delay={0}>
                            <Tooltip.Trigger>
                              <span className="text-muted cursor-help underline decoration-dotted underline-offset-4">
                                N/A
                              </span>
                            </Tooltip.Trigger>
                            <Tooltip.Content>
                              {metric.reason ?? "No data"}
                            </Tooltip.Content>
                          </Tooltip>
                        ) : (
                          format(metric.value)
                        )}
                      </td>
                      <td className="num text-muted text-right">
                        {metric.sector_median === null
                          ? "N/A"
                          : format(metric.sector_median)}
                      </td>
                      <td className="num">
                        {metric.delta_pct === null ? (
                          <span className="text-muted">—</span>
                        ) : (
                          <div className="flex items-center gap-2">
                            <span
                              className={`inline-flex min-w-20 justify-center rounded-full px-2 py-0.5 text-xs font-semibold ${tone}`}
                              aria-label={`vs sector ${formatDeltaPercent(metric.delta_pct)}`}
                            >
                              <span aria-hidden="true">
                                {directionMarker(metric)}{" "}
                              </span>
                              {formatDeltaPercent(metric.delta_pct)}
                            </span>
                            <span
                              className="bg-surface-tertiary relative hidden h-1.5 w-20 rounded-full sm:block"
                              aria-hidden="true"
                            >
                              <span className="bg-border absolute top-1/2 left-1/2 h-3 w-px -translate-y-1/2" />
                              <span
                                className="absolute top-0 h-full rounded-full"
                                style={{
                                  width: `${width}%`,
                                  left:
                                    metric.delta_pct >= 0
                                      ? "50%"
                                      : `${50 - width}%`,
                                  background:
                                    good === null
                                      ? "var(--muted)"
                                      : good
                                        ? "var(--success)"
                                        : "var(--danger)",
                                }}
                              />
                            </span>
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        <p className="text-muted mt-3 text-xs">
          ▲ above sector median · ▼ below · ● at median.{" "}
          {LOWER_IS_BETTER.size > 0 &&
            "For valuation multiples, lower is usually better."}
        </p>
      </SectionCard>
    </section>
  );
}
