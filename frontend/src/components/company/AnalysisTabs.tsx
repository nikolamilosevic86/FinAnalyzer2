/**
 * AnalysisTabs — short-term / long-term structured analysis (P5.4, §4.3 §8).
 *
 * Short-term: upcoming earnings catalysts + the current sentiment
 * snapshot. Long-term: per-model votes with versions and the composite
 * summary. All numbers are model estimates — hedged copy throughout.
 */
import { useState } from "react";
import { HELP } from "../../content/help";
import { HowToRead } from "../charts/HowToRead";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import { useCompanyAnalysis } from "../../hooks/useCompany";
import { formatSigned } from "../../lib/format";

interface AnalysisTabsProps {
  ticker: string;
}

type TabKey = "short" | "long";

export function AnalysisTabs({ ticker }: AnalysisTabsProps) {
  const [tab, setTab] = useState<TabKey>("short");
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
    <section aria-label="Analysis" className="space-y-2">
      <header className="flex items-center gap-2">
        <h3 className="text-medium font-medium">Analysis</h3>
        <HowToRead text={HELP.analysisTabs} />
      </header>

      <div role="tablist" aria-label="Analysis horizon" className="flex gap-1">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "short"}
          onClick={() => setTab("short")}
          className={`rounded-small px-3 py-1 text-small ${
            tab === "short"
              ? "bg-primary text-primary-foreground"
              : "bg-default-100 text-default-600"
          }`}
        >
          Short-term
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "long"}
          onClick={() => setTab("long")}
          className={`rounded-small px-3 py-1 text-small ${
            tab === "long"
              ? "bg-primary text-primary-foreground"
              : "bg-default-100 text-default-600"
          }`}
        >
          Long-term
        </button>
      </div>

      {query.isLoading ? (
        <div className="h-32 w-full rounded-medium bg-default-100 motion-safe:animate-pulse" />
      ) : !data ? (
        <p className="text-small text-default-500">No analysis data available yet.</p>
      ) : tab === "short" ? (
        <div
          role="tabpanel"
          aria-label="Short-term analysis"
          className="space-y-3 rounded-large border-1 border-default-200 bg-content1 p-4"
        >
          <div>
            <h4 className="text-small font-medium">Upcoming earnings</h4>
            {data.short_term.upcoming_earnings.length === 0 ? (
              <p className="text-small text-default-500">No scheduled earnings events.</p>
            ) : (
              <ul className="mt-1 space-y-1">
                {data.short_term.upcoming_earnings.map((event) => (
                  <li key={event.earnings_date} className="text-small">
                    <span className="font-medium tabular-nums">{event.earnings_date}</span>
                    {event.eps_estimate !== null && (
                      <span className="text-default-600">
                        {" "}
                        · EPS est. {event.eps_estimate.toFixed(2)}
                      </span>
                    )}
                    {event.hour && (
                      <span className="text-tiny text-default-500">
                        {" "}
                        · {event.hour === "amc" ? "after market close" : event.hour === "bmo" ? "before market open" : event.hour}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div>
            <h4 className="text-small font-medium">News sentiment now</h4>
            <p className="text-small tabular-nums">
              {formatSigned(data.short_term.sentiment_snapshot.recency_weighted)} recency-weighted
              {" · "}
              {data.short_term.sentiment_snapshot.momentum === null
                ? "momentum N/A"
                : `${formatSigned(data.short_term.sentiment_snapshot.momentum)} momentum`}
              {" · "}
              {data.short_term.sentiment_snapshot.coverage_count} scored articles
            </p>
            {data.short_term.sentiment_snapshot.risk_flag && (
              <p className="mt-1 rounded-small bg-warning-100 px-2 py-1 text-tiny text-warning-700">
                Litigation/regulatory negative detected in recent news.
              </p>
            )}
            {data.short_term.sentiment_snapshot.low_coverage && (
              <p className="mt-1 text-tiny text-default-500">
                Low news coverage — the sentiment signal is weak.
              </p>
            )}
          </div>
        </div>
      ) : (
        <div
          role="tabpanel"
          aria-label="Long-term analysis"
          className="space-y-3 rounded-large border-1 border-default-200 bg-content1 p-4"
        >
          <div>
            <h4 className="text-small font-medium">Model votes</h4>
            {data.long_term.model_votes.length === 0 ? (
              <p className="text-small text-default-500">No ML model votes available yet.</p>
            ) : (
              <ul className="mt-1 space-y-1">
                {data.long_term.model_votes.map((vote) => (
                  <li key={vote.model_name} className="text-small">
                    <span className="font-medium">{vote.model_name}</span>
                    <span className="text-default-600">
                      {" "}
                      · P(up ≥10% in 1y){" "}
                      <span className="tabular-nums">
                        {vote.probability === null ? "N/A" : vote.probability.toFixed(2)}
                      </span>
                      {vote.label && ` · ${vote.label}`}
                    </span>
                    <span className="block text-tiny text-default-500">
                      version {vote.model_version}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-1 text-tiny text-default-500">
              Model estimates from historical patterns — not predictions or advice.
            </p>
          </div>
          {data.long_term.composite && (
            <div>
              <h4 className="text-small font-medium">Composite</h4>
              <p className="text-small tabular-nums">
                {data.long_term.composite.score.toFixed(1)} (grade{" "}
                {data.long_term.composite.grade}, rank {data.long_term.composite.rank})
              </p>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
