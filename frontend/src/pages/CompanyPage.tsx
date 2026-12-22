/**
 * CompanyPage — the company dashboard (P5.4, design §4.3).
 *
 * Sections in the design's order: 1 price/fundamentals header, 2
 * fundamentals grid, 3 Graham intrinsic value, 4 score breakdown, 5
 * news & sentiment, 6 analysts, 7 executives, 8 analysis, 9 peers.
 * Every metric carries HowToRead help; missing data renders N/A with
 * reason (§4.3 data-gap rules).
 */
import { useCompany, useScoreBreakdown } from "../hooks/useCompany";
import { PanelErrorCard } from "../components/errors/PanelErrorCard";
import { PriceChart } from "../components/company/PriceChart";
import { FundamentalsGrid } from "../components/company/FundamentalsGrid";
import { IntrinsicValuePanel } from "../components/company/IntrinsicValuePanel";
import { ScoreBreakdown } from "../components/company/ScoreBreakdown";
import { NewsPanel } from "../components/news/NewsPanel";
import { AnalystPanel } from "../components/company/AnalystPanel";
import { ExecutivesPanel } from "../components/company/ExecutivesPanel";
import { AnalysisTabs } from "../components/company/AnalysisTabs";
import { PeerPanel } from "../components/company/PeerPanel";
import { RankChangeArrow } from "../components/company/RankChangeArrow";
import { ConfidenceBadge } from "../components/dashboard/ConfidenceBadge";
import { formatCurrency } from "../lib/format";
import { addToWatchlist, isOnWatchlist, removeFromWatchlist } from "../lib/watchlist";
import { addCandidate, isCandidate, removeCandidate } from "../lib/candidates";
import { useState } from "react";

interface CompanyPageProps {
  ticker: string;
}

export function CompanyPage({ ticker }: CompanyPageProps) {
  const query = useCompany(ticker);
  const breakdown = useScoreBreakdown(ticker);
  const [onWatchlist, setOnWatchlist] = useState(() => isOnWatchlist(ticker));
  const [candidate, setCandidate] = useState(() => isCandidate(ticker));

  if (query.isLoading) {
    return (
      <div className="p-4" aria-busy="true">
        <div className="h-8 w-64 rounded-medium bg-default-100 motion-safe:animate-pulse" />
        <div className="mt-4 h-96 rounded-medium bg-default-100 motion-safe:animate-pulse" />
      </div>
    );
  }

  if (query.isError) {
    return (
      <div className="p-4">
        <PanelErrorCard
          message={`Could not load the page for ${ticker}. The company may not be in the tracked universe.`}
          correlationId={(query.error as { correlationId?: string }).correlationId ?? ""}
          onRetry={() => void query.refetch()}
        />
      </div>
    );
  }

  const data = query.data;
  if (!data) {
    return null;
  }

  const { profile, price } = data;
  const composite = breakdown.data?.composite ?? null;
  const pillarScores = Object.fromEntries(
    (breakdown.data?.pillars ?? [])
      .filter((pillar) => pillar.normalized !== null)
      .map((pillar) => [pillar.pillar, pillar.normalized as number]),
  );

  return (
    <div className="space-y-6 p-4">
      {/* Section 1: header with profile + price meta */}
      <header className="space-y-1">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h1 className="text-large font-semibold">
            {profile.name}{" "}
            <span className="text-default-500">({profile.ticker})</span>
          </h1>
          <span className="text-small text-default-500">
            {profile.exchange ?? "—"} · {profile.sector ?? "Sector N/A"}
            {profile.industry ? ` · ${profile.industry}` : ""}
          </span>
          <span className="flex gap-1">
            {profile.is_sp500 && (
              <span className="rounded-small bg-default-100 px-1.5 py-0.5 text-tiny text-default-600">
                S&amp;P 500
              </span>
            )}
            {profile.is_eurostoxx50 && (
              <span className="rounded-small bg-default-100 px-1.5 py-0.5 text-tiny text-default-600">
                Euro Stoxx 50
              </span>
            )}
            {profile.is_dax && (
              <span className="rounded-small bg-default-100 px-1.5 py-0.5 text-tiny text-default-600">
                DAX
              </span>
            )}
          </span>
        </div>
        <p className="text-small tabular-nums">
          {price.close === null ? (
            <span className="text-default-500" title={price.reason ?? undefined}>
              Price N/A
            </span>
          ) : (
            <>
              <strong>{formatCurrency(price.close, profile.currency)}</strong>
              {price.as_of && <span className="text-default-500"> · {price.as_of}</span>}
              {price.week_52_low !== null && price.week_52_high !== null && (
                <span className="text-default-500">
                  {" "}
                  · 52w {formatCurrency(price.week_52_low, profile.currency)} –{" "}
                  {formatCurrency(price.week_52_high, profile.currency)}
                </span>
              )}
            </>
          )}
        </p>
        {composite && (
          <p
            className="flex flex-wrap items-center gap-2 text-small"
            data-testid="company-header-score"
          >
            <span className="tabular-nums">
              Score <strong>{composite.score.toFixed(1)}</strong> ({composite.grade})
            </span>
            <ConfidenceBadge pillars={pillarScores} />
            <span className="text-default-500">
              rank #{composite.rank} <RankChangeArrow rankChange={composite.rank_change} />
            </span>
          </p>
        )}
        <button
          type="button"
          aria-pressed={onWatchlist}
          data-testid="watchlist-toggle"
          onClick={() => {
            const next = onWatchlist
              ? removeFromWatchlist(ticker)
              : addToWatchlist(ticker);
            setOnWatchlist(next.includes(ticker.toUpperCase()));
          }}
          className={`w-fit rounded-small border-1 px-3 py-1 text-small ${
            onWatchlist
              ? "border-warning-400 bg-warning-50 text-warning-700"
              : "border-default-300 hover:bg-default-100"
          }`}
        >
          {onWatchlist ? "★ On watchlist" : "☆ Add to watchlist"}
        </button>
        <button
          type="button"
          aria-pressed={candidate}
          data-testid="candidate-toggle"
          onClick={() => {
            const next = candidate ? removeCandidate(ticker) : addCandidate(ticker);
            setCandidate(next.includes(ticker.toUpperCase()));
          }}
          className={`w-fit rounded-small border-1 px-3 py-1 text-small ${
            candidate
              ? "border-primary-400 bg-primary-50 text-primary-700"
              : "border-default-300 hover:bg-default-100"
          }`}
        >
          {candidate ? "✓ Portfolio candidate" : "+ Add to portfolio candidates"}
        </button>
      </header>

      {/* Section 1/2: price chart + fundamentals grid */}
      <div className="grid gap-6 lg:grid-cols-2">
        <PriceChart ticker={profile.ticker} currency={profile.currency} />
        <FundamentalsGrid
          metrics={data.fundamentals}
          currency={profile.currency}
          asOf={data.fundamentals_as_of}
        />
      </div>

      {/* Section 3: Graham intrinsic value */}
      <IntrinsicValuePanel ticker={profile.ticker} currency={profile.currency} />

      {/* Section 4: score breakdown */}
      <ScoreBreakdown ticker={profile.ticker} />

      {/* Section 5: news & sentiment */}
      <NewsPanel ticker={profile.ticker} />

      {/* Section 6: analysts */}
      <AnalystPanel ticker={profile.ticker} currency={profile.currency} />

      {/* Section 7: executives + insider summary */}
      <ExecutivesPanel ticker={profile.ticker} />

      {/* Section 8: analysis tabs */}
      <AnalysisTabs ticker={profile.ticker} />

      {/* Section 9: peers */}
      <PeerPanel ticker={profile.ticker} />
    </div>
  );
}
