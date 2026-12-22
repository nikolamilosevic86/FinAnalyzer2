/**
 * ComparePage — side-by-side comparison of 2–4 tickers (P5.6, F17).
 *
 * Metrics-as-rows layout: each metric row shows every ticker's value
 * with the best-in-row chip (context-aware direction: lower is better
 * for valuation multiples, higher for yields/scores). Ticker selection
 * via a bounded input; the group median anchors every delta.
 */
import { CircleExclamation, Medal, ScalesBalanced } from "@gravity-ui/icons";
import { Button, Card, Skeleton } from "@heroui/react";
import { useState } from "react";
import { PanelErrorCard } from "../components/errors/PanelErrorCard";
import { ScoreBadge } from "../components/dashboard/ScoreBadge";
import { GRADE_COLOR, SERIES_COLORS } from "../components/charts/chartTheme";
import { TickerAvatar } from "../components/dashboard/RankingTable";
import { PillarRadar } from "../components/compare/PillarRadar";
import { EmptyState } from "../components/ui/EmptyState";
import { PageHeader } from "../components/ui/PageHeader";
import { ScoreRing } from "../components/ui/ScoreRing";
import { SectionCard } from "../components/ui/SectionCard";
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
function bestTickerFor(metric: string, rows: CompareRow[]): string | null {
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
    .filter(
      (entry): entry is { ticker: string; value: number } =>
        entry.value !== null,
    );
  if (values.length < 2) {
    return null;
  }
  const lowerIsBetter = LOWER_IS_BETTER.has(metric);
  return values.reduce((best, entry) =>
    lowerIsBetter
      ? entry.value < best.value
        ? entry
        : best
      : entry.value > best.value
        ? entry
        : best,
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

const SUGGESTIONS = ["AAPL, MSFT, GOOGL", "JPM, BAC, WFC", "KO, PEP"];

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

  const tooMany = parsedInput.length > 4;
  const tooFew = parsedInput.length === 1;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        eyebrow="Side by side"
        title="Compare"
        help={<HowToRead text={HELP.peers} />}
        description="Line up 2–4 companies: the radar shows the shape of their six pillar scores, the table highlights the best value in each metric."
      />

      <Card className="border-border/60 gap-3 border p-5">
        <form
          className="flex flex-col gap-3 sm:flex-row sm:items-end"
          onSubmit={(event) => {
            event.preventDefault();
            submit();
          }}
        >
          <div className="flex flex-1 flex-col gap-1.5">
            <label className="text-sm font-medium" htmlFor="compare-tickers">
              Tickers (2–4, comma-separated)
            </label>
            <input
              id="compare-tickers"
              value={input}
              onChange={(event) => setInput(event.target.value)}
              placeholder="AAPL, MSFT, GOOG"
              autoComplete="off"
              className={`input w-full uppercase placeholder:normal-case ${tooMany || tooFew ? "border-danger" : ""}`}
              aria-invalid={tooMany || tooFew || undefined}
            />
          </div>
          <Button
            type="submit"
            variant="primary"
            onPress={submit}
            className="sm:w-36"
          >
            <ScalesBalanced className="size-4" />
            Compare
          </Button>
        </form>
        {tooMany && (
          <p
            role="alert"
            className="text-danger flex items-center gap-1.5 text-sm"
          >
            <CircleExclamation className="size-4" />
            At most 4 tickers can be compared.
          </p>
        )}
        {tooFew && (
          <p
            role="status"
            className="text-danger flex items-center gap-1.5 text-sm"
          >
            <CircleExclamation className="size-4" />
            Enter at least two tickers to compare.
          </p>
        )}
        <div className="text-muted flex flex-wrap items-center gap-2 text-xs">
          <span>Try:</span>
          {SUGGESTIONS.map((s) => (
            <button
              key={s}
              type="button"
              className="bg-surface-secondary hover:bg-surface-tertiary text-foreground rounded-full px-2.5 py-1 font-medium transition-colors"
              onClick={() => {
                setInput(s);
                setTickers(parseTickers(s));
              }}
            >
              {s}
            </button>
          ))}
        </div>
      </Card>

      {query.isError ? (
        <PanelErrorCard
          message="Could not load the comparison. Check the tickers and try again."
          correlationId={
            (query.error as { correlationId?: string }).correlationId ?? ""
          }
          onRetry={() => void query.refetch()}
        />
      ) : query.isLoading && tickers.length >= 2 ? (
        <div className="grid gap-6 lg:grid-cols-2">
          <Skeleton className="h-96 rounded-2xl" />
          <Skeleton className="h-96 rounded-2xl" />
        </div>
      ) : query.data ? (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {query.data.rows.map((row, index) => (
              <Card
                key={row.ticker}
                className="border-border/60 relative gap-3 overflow-hidden border p-4"
              >
                <span
                  className="absolute inset-x-0 top-0 h-1"
                  style={{
                    background: SERIES_COLORS[index % SERIES_COLORS.length],
                  }}
                  aria-hidden="true"
                />
                <div className="flex items-center gap-3">
                  <TickerAvatar ticker={row.ticker} />
                  <div className="min-w-0">
                    <div className="font-semibold">{row.ticker}</div>
                    <div className="text-muted truncate text-xs">
                      {row.sector ?? row.currency}
                    </div>
                  </div>
                  {row.composite && (
                    <div className="ml-auto">
                      <ScoreRing
                        value={row.composite.score}
                        size={48}
                        stroke={5}
                        color={
                          GRADE_COLOR[row.composite.grade] ?? "var(--accent)"
                        }
                      >
                        <span className="text-sm font-bold">
                          {row.composite.grade}
                        </span>
                      </ScoreRing>
                    </div>
                  )}
                </div>
                <div className="text-muted truncate text-xs">{row.name}</div>
                {row.composite && (
                  <div className="text-muted num text-xs">
                    rank #{row.composite.rank}
                  </div>
                )}
              </Card>
            ))}
          </div>

          <div className="grid gap-6 xl:grid-cols-5">
            <div className="xl:col-span-2">
              <PillarRadar rows={query.data.rows} />
            </div>
            <section aria-label="Comparison table" className="xl:col-span-3">
              <SectionCard
                title="Metrics"
                as="h3"
                icon={<Medal className="size-4.5" />}
                description="Best value in each row is highlighted"
                className="h-full"
              >
                <div className="overflow-x-auto">
                  <table className="fa-table">
                    <caption className="sr-only">
                      Side-by-side comparison. {HELP.peers}
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Metric</th>
                        {query.data.rows.map((row, index) => (
                          <th scope="col" key={row.ticker}>
                            <span className="text-foreground flex items-center gap-1.5 normal-case">
                              <span
                                className="size-2 rounded-full"
                                style={{
                                  background:
                                    SERIES_COLORS[index % SERIES_COLORS.length],
                                }}
                                aria-hidden="true"
                              />
                              {row.ticker}
                            </span>
                            <span className="text-muted block max-w-32 truncate text-[10px] font-normal normal-case">
                              {row.name}
                            </span>
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      <tr className="fa-row-hover">
                        <td className="font-medium">Score</td>
                        {query.data.rows.map((row) => (
                          <td key={row.ticker}>
                            {row.composite ? (
                              <ScoreBadge
                                score={row.composite.score}
                                grade={row.composite.grade}
                              />
                            ) : (
                              <span className="text-muted">N/A</span>
                            )}
                          </td>
                        ))}
                      </tr>
                      {query.data.rows[0]?.metrics.map((metric) => {
                        const best = bestTickerFor(
                          metric.metric,
                          query.data?.rows ?? [],
                        );
                        return (
                          <tr key={metric.metric} className="fa-row-hover">
                            <td
                              data-testid={`compare-metric-${metric.metric}`}
                              className="font-medium"
                            >
                              {METRIC_LABELS[metric.metric] ?? metric.metric}
                            </td>
                            {query.data.rows.map((row) => {
                              const value =
                                row.metrics.find(
                                  (m) => m.metric === metric.metric,
                                )?.value ?? null;
                              const isBest = best === row.ticker;
                              return (
                                <td key={row.ticker} className="num">
                                  {value === null ? (
                                    <span className="text-muted">N/A</span>
                                  ) : (
                                    <span
                                      className={`inline-flex items-center gap-1.5 ${isBest ? "font-semibold" : ""}`}
                                    >
                                      {formatMetric(
                                        metric.metric,
                                        value,
                                        row.currency,
                                      )}
                                      {isBest && (
                                        <span className="bg-success-soft text-success-soft-foreground rounded-full px-1.5 py-0.5 text-[10px] font-bold uppercase">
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
                </div>
              </SectionCard>
            </section>
          </div>
        </>
      ) : (
        <Card className="border-border/60 border p-2">
          <EmptyState icon={<ScalesBalanced className="size-5" />} height={240}>
            Enter 2–4 tickers above to compare them side by side.
          </EmptyState>
        </Card>
      )}
    </div>
  );
}
