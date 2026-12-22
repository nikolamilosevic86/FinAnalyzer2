/**
 * ComparePage — side-by-side comparison of 2–4 tickers (P5.6, F17).
 *
 * Metrics-as-rows layout: each metric row shows every ticker's value
 * with the best-in-row chip (context-aware direction: lower is better
 * for valuation multiples, higher for yields/scores). Ticker selection
 * via a bounded input; the group median anchors every delta.
 */
import { useState } from "react";
import { PanelErrorCard } from "../components/errors/PanelErrorCard";
import { ScoreBadge } from "../components/dashboard/ScoreBadge";
import { PillarRadar } from "../components/compare/PillarRadar";
import { useCompare } from "../hooks/useCompare";
import { HELP } from "../content/help";
import { HowToRead } from "../components/charts/HowToRead";
import { formatCurrencyCompact } from "../lib/format";
import type { CompareRow } from "../api/company";

/** Metrics where a lower value is the better position. */
const LOWER_IS_BETTER = new Set([
  "pe_ratio",
  "forward_pe",
  "pb_ratio",
  "ps_ratio",
]);

const METRIC_LABELS: Record<string, string> = {
  pe_ratio: "P/E",
  forward_pe: "Forward P/E",
  pb_ratio: "P/B",
  ps_ratio: "P/S",
  market_cap: "Market cap",
  dividend_yield: "Dividend yield",
};

interface ComparePageProps {
  /** Preselected tickers (e.g. from a peer "Compare" button). */
  initialTickers?: string[];
}

/** Parse the free-text ticker input into an uppercase list. */
function parseTickers(input: string): string[] {
  return [
    ...new Set(
      input
        .split(",")
        .map((ticker) => ticker.trim().toUpperCase())
        .filter(Boolean),
    ),
  ];
}

/** The best ticker for one metric row (null when no values). */
function bestTickerFor(
  metric: string,
  rows: CompareRow[],
): string | null {
  // Market caps in mixed-currency comparisons are not comparable without
  // FX — suppress the "best" chip rather than mis-rank (§5.1.5).
  if (metric === "market_cap") {
    const currencies = new Set(rows.map((row) => row.currency));
    if (currencies.size > 1) {
      return null;
    }
  }
  const values = rows
    .map((row) => ({
      ticker: row.ticker,
      value: row.metrics.find((m) => m.metric === metric)?.value ?? null,
    }))
    .filter((entry): entry is { ticker: string; value: number } => entry.value !== null);
  if (values.length < 2) {
    return null;
  }
  const lowerIsBetter = LOWER_IS_BETTER.has(metric);
  return values.reduce((best, entry) =>
    lowerIsBetter ? (entry.value < best.value ? entry : best) : entry.value > best.value ? entry : best,
  ).ticker;
}

function formatMetric(metric: string, value: number, currency: string): string {
  if (metric === "market_cap") {
    return formatCurrencyCompact(value, currency);
  }
  if (metric === "dividend_yield") {
    return `${(value * 100).toFixed(1)}%`;
  }
  return value.toFixed(2);
}

export function ComparePage({ initialTickers = [] }: ComparePageProps) {
  const [input, setInput] = useState(initialTickers.join(","));
  const [tickers, setTickers] = useState<string[]>(initialTickers);
  const query = useCompare(tickers);
  const parsedInput = parseTickers(input);

  const submit = (): void => {
    if (parsedInput.length >= 2 && parsedInput.length <= 4) {
      setTickers(parsedInput);
    }
  };

  return (
    <div className="space-y-4 p-4">
      <header className="flex items-center gap-2">
        <h1 className="text-large font-semibold">Compare</h1>
        <HowToRead text={HELP.peers} />
      </header>

      <div className="flex flex-wrap items-center gap-2">
        <label className="text-small text-default-600" htmlFor="compare-tickers">
          Tickers (2–4, comma-separated)
        </label>
        <input
          id="compare-tickers"
          value={input}
          onChange={(event) => setInput(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              submit();
            }
          }}
          placeholder="AAPL, MSFT, GOOG"
          className="rounded-small border-1 border-default-300 bg-content1 px-2 py-1 text-small"
        />
        <button
          type="button"
          onClick={submit}
          className="rounded-small border-1 border-default-300 px-3 py-1 text-small hover:bg-default-100"
        >
          Compare
        </button>
        {parsedInput.length > 4 && (
          <p role="alert" className="text-small text-danger-600">
            At most 4 tickers can be compared.
          </p>
        )}
      </div>

      {parsedInput.length === 1 && (
        <p role="status" className="text-small text-danger-600">
          Enter at least two tickers to compare.
        </p>
      )}

      {query.isError ? (
        <PanelErrorCard
          message="Could not load the comparison. Check the tickers and try again."
          correlationId={(query.error as { correlationId?: string }).correlationId ?? ""}
          onRetry={() => void query.refetch()}
        />
      ) : query.isLoading && tickers.length >= 2 ? (
        <div className="h-64 w-full rounded-medium bg-default-100 motion-safe:animate-pulse" />
      ) : query.data ? (
        <>
          <PillarRadar rows={query.data.rows} />
          <section aria-label="Comparison table" className="overflow-x-auto">
          <table className="w-full border-collapse text-small">
            <caption className="sr-only">
              Side-by-side comparison. {HELP.peers}
            </caption>
            <thead>
              <tr className="border-b-1 border-default-200 text-left text-default-600">
                <th scope="col" className="p-2">Metric</th>
                {query.data.rows.map((row) => (
                  <th scope="col" key={row.ticker} className="p-2">
                    {row.ticker}
                    <span className="block text-tiny font-normal text-default-500">
                      {row.name}
                    </span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr className="border-b-1 border-default-100">
                <td className="p-2 font-medium">Score</td>
                {query.data.rows.map((row) => (
                  <td key={row.ticker} className="p-2">
                    {row.composite ? (
                      <ScoreBadge score={row.composite.score} grade={row.composite.grade} />
                    ) : (
                      <span className="text-default-400">N/A</span>
                    )}
                  </td>
                ))}
              </tr>
              {query.data.rows[0]?.metrics.map((metric) => {
                const best = bestTickerFor(metric.metric, query.data?.rows ?? []);
                return (
                  <tr key={metric.metric} className="border-b-1 border-default-100">
                    <td data-testid={`compare-metric-${metric.metric}`} className="p-2 font-medium">
                      {METRIC_LABELS[metric.metric] ?? metric.metric}
                    </td>
                    {query.data.rows.map((row) => {
                      const value =
                        row.metrics.find((m) => m.metric === metric.metric)?.value ?? null;
                      const isBest = best === row.ticker;
                      return (
                        <td key={row.ticker} className="p-2 tabular-nums">
                          {value === null ? (
                            <span className="text-default-400">N/A</span>
                          ) : (
                            <span className="inline-flex items-center gap-1">
                              {formatMetric(metric.metric, value, row.currency)}
                              {isBest && (
                                <span className="rounded-small bg-success-100 px-1.5 py-0.5 text-tiny font-medium text-success-700">
                                  best
                                </span>
                              )}
                            </span>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
          </section>
        </>
      ) : (
        <p className="text-small text-default-500">
          Enter 2–4 tickers above to compare them side by side.
        </p>
      )}
    </div>
  );
}
