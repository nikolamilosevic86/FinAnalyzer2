/**
 * AnalystPanel — consensus + rating distribution bar (P5.4, §4.3 §6).
 *
 * The five-bucket distribution renders as a horizontal stacked bar with
 * the exact counts listed (never color-only); low coverage (< 5
 * analysts) is flagged.
 */
import { HELP } from "../../content/help";
import { HowToRead } from "../charts/HowToRead";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import { useCompanyAnalysts } from "../../hooks/useCompany";
import { formatCurrency } from "../../lib/format";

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

/** Bucket → theme token (HeroUI semantic tokens, not raw colors). */
const BUCKET_TONE: Record<(typeof BUCKETS)[number], string> = {
  strong_buy: "bg-success-500",
  buy: "bg-success-300",
  hold: "bg-default-300",
  sell: "bg-warning-300",
  strong_sell: "bg-danger-400",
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

  return (
    <section
      aria-label="Analyst consensus"
      className="rounded-large border-1 border-default-200 bg-content1 p-4"
    >
      <header className="mb-2 flex items-center gap-2">
        <h3 className="text-medium font-medium">Analyst consensus</h3>
        <HowToRead text={HELP.analystDistribution} />
      </header>

      {query.isLoading ? (
        <div className="h-24 w-full rounded-medium bg-default-100 motion-safe:animate-pulse" />
      ) : !data || data.consensus === null ? (
        <p className="text-small text-default-500">
          {data?.reason ?? "No analyst data available yet."}
        </p>
      ) : (
        <>
          <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1">
            <p className="text-small font-medium capitalize">{data.consensus}</p>
            {data.mean_target !== null && (
              <p className="text-small tabular-nums text-default-600">
                mean target {formatCurrency(data.mean_target, currency)}
                {data.low_target !== null && data.high_target !== null && (
                  <>
                    {" "}
                    ({formatCurrency(data.low_target, currency)} –{" "}
                    {formatCurrency(data.high_target, currency)})
                  </>
                )}
              </p>
            )}
            {data.analyst_count !== null && (
              <p className="text-small tabular-nums text-default-600">
                {data.analyst_count} analysts
                {data.analyst_count < 5 && (
                  <span className="ml-1 rounded-small bg-warning-100 px-1.5 py-0.5 text-tiny text-warning-700">
                    low coverage
                  </span>
                )}
              </p>
            )}
          </div>

          {data.distribution && (
            <div className="mt-3">
              <div
                role="img"
                aria-label={`Analyst rating distribution: ${BUCKETS.map(
                  (bucket) => `${BUCKET_LABELS[bucket]} ${data.distribution?.[bucket] ?? 0}`,
                ).join(", ")}`}
                className="flex h-4 w-full overflow-hidden rounded-small"
              >
                {BUCKETS.map((bucket) => {
                  const count = data.distribution?.[bucket] ?? 0;
                  const total = BUCKETS.reduce(
                    (sum, key) => sum + (data.distribution?.[key] ?? 0),
                    0,
                  );
                  if (count === 0 || total === 0) return null;
                  return (
                    <div
                      key={bucket}
                      className={BUCKET_TONE[bucket]}
                      style={{ width: `${(count / total) * 100}%` }}
                    />
                  );
                })}
              </div>
              <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-tiny text-default-600">
                {BUCKETS.map((bucket) => (
                  <li key={bucket} className="flex items-center gap-1">
                    <span
                      aria-hidden="true"
                      className={`inline-block h-2 w-2 rounded-full ${BUCKET_TONE[bucket]}`}
                    />
                    {BUCKET_LABELS[bucket]}:{" "}
                    <span className="tabular-nums">{data.distribution?.[bucket] ?? 0}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </section>
  );
}
