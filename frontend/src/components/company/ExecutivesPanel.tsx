/**
 * ExecutivesPanel — officers + six-month insider net (P5.4, §4.3 §7).
 *
 * The insider summary shows buys/sells/net with the exact numbers;
 * the copy hedges (insider selling has many benign reasons).
 */
import { Person } from "@gravity-ui/icons";
import { Avatar, Skeleton } from "@heroui/react";
import { HELP } from "../../content/help";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import { useExecutives } from "../../hooks/useCompany";
import { EmptyState } from "../ui/EmptyState";
import { SectionCard } from "../ui/SectionCard";

interface ExecutivesPanelProps {
  ticker: string;
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");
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
  const summary = data?.insider_summary ?? null;
  const totalTrades = summary ? summary.buys_6m + summary.sells_6m : 0;

  return (
    <section aria-label="Executives and insider activity" className="h-full">
      <SectionCard
        title="Executives"
        as="h3"
        icon={<Person className="size-4.5" />}
        help={HELP.insiderSummary}
        className="h-full"
      >
        {query.isLoading ? (
          <Skeleton className="h-40 w-full rounded-2xl" />
        ) : !data || !data.executives?.length ? (
          <EmptyState height={160} icon={<Person className="size-5" />}>
            {data?.reason ?? "No executive data available yet."}
          </EmptyState>
        ) : (
          <div className="flex flex-col gap-4">
            <ul className="flex flex-col gap-1">
              {data.executives.map((executive) => (
                <li
                  key={executive.name}
                  className="hover:bg-surface-secondary/60 flex items-center gap-3 rounded-xl px-2 py-1.5 transition-colors"
                >
                  <Avatar size="sm" color="accent" variant="soft">
                    <Avatar.Fallback>
                      {initials(executive.name)}
                    </Avatar.Fallback>
                  </Avatar>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-medium">
                      {executive.name}
                    </div>
                    <div className="text-muted truncate text-xs">
                      {executive.title ?? "Officer"}
                      {executive.since !== null &&
                        ` · since ${executive.since}`}
                      {executive.age !== null && ` · age ${executive.age}`}
                    </div>
                  </div>
                </li>
              ))}
            </ul>

            {summary && (
              <div className="bg-surface-secondary/60 rounded-2xl p-4">
                <p className="text-muted text-xs font-medium tracking-wide uppercase">
                  Insider activity, last 6 months
                </p>
                <p className="num mt-1 text-sm">
                  {summary.buys_6m} buys · {summary.sells_6m} sells · net{" "}
                  <strong
                    className={
                      summary.net_shares_6m >= 0
                        ? "text-success"
                        : "text-danger"
                    }
                  >
                    {summary.net_shares_6m > 0 ? "+" : ""}
                    {summary.net_shares_6m.toLocaleString("en-US")}
                  </strong>{" "}
                  shares
                </p>
                {totalTrades > 0 && (
                  <div
                    className="mt-2 flex h-2 overflow-hidden rounded-full"
                    aria-hidden="true"
                  >
                    <span
                      className="bg-success h-full"
                      style={{
                        width: `${(summary.buys_6m / totalTrades) * 100}%`,
                      }}
                    />
                    <span
                      className="bg-danger h-full"
                      style={{
                        width: `${(summary.sells_6m / totalTrades) * 100}%`,
                      }}
                    />
                  </div>
                )}
                <p className="text-muted mt-2 text-xs">
                  Insider selling has many benign reasons (diversification,
                  taxes); treat this as context, not a signal.
                </p>
              </div>
            )}
          </div>
        )}
      </SectionCard>
    </section>
  );
}
