/**
 * AnalysisTabs — short-term / long-term structured analysis (P5.4, §4.3 §8).
 *
 * Short-term: upcoming earnings catalysts + the current sentiment
 * snapshot. Long-term: per-model votes with versions and the composite
 * summary. All numbers are model estimates — hedged copy throughout.
 */
import { Calendar, Pulse, ShieldExclamation, Target } from "@gravity-ui/icons";
import { Skeleton, Tabs } from "@heroui/react";
import { HELP } from "../../content/help";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import { useCompanyAnalysis } from "../../hooks/useCompany";
import { ModelVotes } from "./ModelVotes";
import { formatSigned } from "../../lib/format";
import { EmptyState } from "../ui/EmptyState";
import { SectionCard } from "../ui/SectionCard";

interface AnalysisTabsProps {
  ticker: string;
}

function hourLabel(hour: string): string {
  return hour === "amc"
    ? "after market close"
    : hour === "bmo"
      ? "before market open"
      : hour;
}

/** Diverging −1…+1 bar for a signed signal. */
function SignedBar({ value }: { value: number }) {
  const clamped = Math.max(-1, Math.min(1, value));
  const width = Math.abs(clamped) * 50;
  return (
    <div
      className="bg-surface-tertiary relative h-2 w-full rounded-full"
      aria-hidden="true"
    >
      <span className="bg-border absolute top-1/2 left-1/2 h-4 w-px -translate-y-1/2" />
      <span
        className="absolute top-0 h-full rounded-full"
        style={{
          left: clamped >= 0 ? "50%" : `${50 - width}%`,
          width: `${width}%`,
          background: clamped >= 0 ? "var(--success)" : "var(--danger)",
        }}
      />
    </div>
  );
}

export function AnalysisTabs({ ticker }: AnalysisTabsProps) {
  const query = useCompanyAnalysis(ticker);

  if (query.isError) {
    return (
      <PanelErrorCard
        message="Could not load the analysis."
        correlationId=""
        onRetry={() => void query.refetch()}
      />
    );
  }

  const data = query.data;

  return (
    <section aria-label="Analysis" className="h-full">
      <SectionCard
        title="Analysis"
        as="h3"
        icon={<Target className="size-4.5" />}
        help={HELP.analysisTabs}
        className="h-full"
      >
        {query.isLoading ? (
          <Skeleton className="h-40 w-full rounded-2xl" />
        ) : !data ? (
          <EmptyState height={160}>No analysis data available yet.</EmptyState>
        ) : (
          <Tabs defaultSelectedKey="short" className="w-full">
            <Tabs.ListContainer>
              <Tabs.List aria-label="Analysis horizon">
                <Tabs.Tab id="short">
                  Short-term
                  <Tabs.Indicator />
                </Tabs.Tab>
                <Tabs.Tab id="long">
                  Long-term
                  <Tabs.Indicator />
                </Tabs.Tab>
              </Tabs.List>
            </Tabs.ListContainer>

            <Tabs.Panel
              id="short"
              aria-label="Short-term analysis"
              className="pt-4"
            >
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="bg-surface-secondary/60 rounded-2xl p-4">
                  <h4 className="flex items-center gap-2 text-sm font-semibold">
                    <Calendar className="text-accent size-4" />
                    Upcoming earnings
                  </h4>
                  {data.short_term.upcoming_earnings.length === 0 ? (
                    <p className="text-muted mt-2 text-sm">
                      No scheduled earnings events.
                    </p>
                  ) : (
                    <ul className="mt-3 flex flex-col gap-2">
                      {data.short_term.upcoming_earnings.map((event) => (
                        <li
                          key={event.earnings_date}
                          className="bg-surface flex items-center justify-between gap-2 rounded-xl px-3 py-2 text-sm"
                        >
                          <span className="num font-semibold">
                            {event.earnings_date}
                          </span>
                          <span className="text-muted text-xs">
                            {event.eps_estimate !== null && (
                              <>EPS est. {event.eps_estimate.toFixed(2)}</>
                            )}
                            {event.hour && <> · {hourLabel(event.hour)}</>}
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div className="bg-surface-secondary/60 rounded-2xl p-4">
                  <h4 className="flex items-center gap-2 text-sm font-semibold">
                    <Pulse className="text-accent size-4" />
                    News sentiment now
                  </h4>
                  {data.short_term.sentiment_snapshot.coverage_count === 0 ? (
                    <p className="text-muted mt-2 text-sm">
                      {HELP.sentimentNoNews}
                    </p>
                  ) : (
                    <>
                      <p className="num mt-2 text-sm">
                        {formatSigned(
                          data.short_term.sentiment_snapshot.recency_weighted,
                        )}{" "}
                        recency-weighted
                        {" · "}
                        {data.short_term.sentiment_snapshot.momentum === null
                          ? "momentum N/A"
                          : `${formatSigned(data.short_term.sentiment_snapshot.momentum)} momentum`}
                        {" · "}
                        {data.short_term.sentiment_snapshot.coverage_count}{" "}
                        scored articles
                      </p>
                      <div className="mt-3">
                        <SignedBar
                          value={
                            data.short_term.sentiment_snapshot.recency_weighted
                          }
                        />
                        <div
                          className="text-muted mt-1 flex justify-between text-[10px]"
                          aria-hidden="true"
                        >
                          <span>−1 negative</span>
                          <span>+1 positive</span>
                        </div>
                      </div>
                    </>
                  )}
                  {data.short_term.sentiment_snapshot.risk_flag && (
                    <p className="bg-warning-soft text-warning-soft-foreground mt-3 flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium">
                      <ShieldExclamation className="size-4" />
                      Litigation/regulatory negative detected in recent news.
                    </p>
                  )}
                  {data.short_term.sentiment_snapshot.low_coverage && (
                    <p className="text-muted mt-2 text-xs">
                      {HELP.sentimentLowCoverage}
                    </p>
                  )}
                </div>
              </div>
            </Tabs.Panel>

            <Tabs.Panel
              id="long"
              aria-label="Long-term analysis"
              className="pt-4"
            >
              <div className="grid gap-4 sm:grid-cols-3">
                <div className="sm:col-span-2">
                  <ModelVotes votes={data.long_term.model_votes} />
                </div>
                {data.long_term.composite && (
                  <div className="bg-surface-secondary/60 rounded-2xl p-4">
                    <h4 className="text-sm font-semibold">Composite</h4>
                    <p className="num mt-2 text-2xl font-semibold">
                      {data.long_term.composite.score.toFixed(1)}
                    </p>
                    <p className="text-muted text-xs">
                      grade {data.long_term.composite.grade}, rank{" "}
                      {data.long_term.composite.rank}
                    </p>
                  </div>
                )}
              </div>
            </Tabs.Panel>
          </Tabs>
        )}
      </SectionCard>
    </section>
  );
}
