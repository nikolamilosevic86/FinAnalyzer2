/**
 * ExecutivesPanel — officers + six-month insider net (P5.4, §4.3 §7).
 *
 * The insider summary shows buys/sells/net with the exact numbers;
 * the copy hedges (insider selling has many benign reasons).
 */
import { HELP } from "../../content/help";
import { HowToRead } from "../charts/HowToRead";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import { useExecutives } from "../../hooks/useCompany";

interface ExecutivesPanelProps {
  ticker: string;
}

export function ExecutivesPanel({ ticker }: ExecutivesPanelProps) {
  const query = useExecutives(ticker);

  if (query.isError) {
    return (
      <PanelErrorCard
        message="Could not load executives."
        correlationId=""
        onRetry={() => void query.refetch()}
      />
    );
  }

  const data = query.data;

  return (
    <section
      aria-label="Executives and insider activity"
      className="rounded-large border-1 border-default-200 bg-content1 p-4"
    >
      <header className="mb-2 flex items-center gap-2">
        <h3 className="text-medium font-medium">Executives</h3>
        <HowToRead text={HELP.insiderSummary} />
      </header>

      {query.isLoading ? (
        <div className="h-24 w-full rounded-medium bg-default-100 motion-safe:animate-pulse" />
      ) : !data || data.executives.length === 0 ? (
        <p className="text-small text-default-500">
          {data?.reason ?? "No executive data available yet."}
        </p>
      ) : (
        <>
          <ul className="space-y-1">
            {data.executives.map((executive) => (
              <li key={executive.name} className="flex items-baseline justify-between gap-3">
                <span className="text-small font-medium">{executive.name}</span>
                <span className="text-tiny text-default-500">
                  {executive.title ?? "Officer"}
                  {executive.since !== null && ` · since ${executive.since}`}
                  {executive.age !== null && ` · age ${executive.age}`}
                </span>
              </li>
            ))}
          </ul>

          {data.insider_summary && (
            <div className="mt-3 border-t-1 border-default-100 pt-2">
              <p className="text-tiny font-medium text-default-600">
                Insider activity, last 6 months
              </p>
              <p className="text-small tabular-nums">
                {data.insider_summary.buys_6m} buys · {data.insider_summary.sells_6m} sells ·
                net{" "}
                <strong>
                  {data.insider_summary.net_shares_6m > 0 ? "+" : ""}
                  {data.insider_summary.net_shares_6m.toLocaleString("en-US")}
                </strong>{" "}
                shares
              </p>
              <p className="mt-1 text-tiny text-default-500">
                Insider selling has many benign reasons (diversification,
                taxes); treat this as context, not a signal.
              </p>
            </div>
          )}
        </>
      )}
    </section>
  );
}
