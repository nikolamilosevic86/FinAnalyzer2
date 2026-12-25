/**
 * CompanyPage — the company dashboard (P5.4, design §4.3).
 *
 * Sections in the design's order: 1 price/fundamentals header, 2
 * fundamentals grid, annual financial statements (SEC 10-K), 3 Graham
 * intrinsic value, 4 score breakdown, 5
 * news & sentiment, 6 analysts, 7 executives, 8 analysis, 9 peers.
 * Every metric carries HowToRead help; missing data renders N/A with
 * reason (§4.3 data-gap rules).
 */
import { Briefcase, Check, Star, StarFill } from "@gravity-ui/icons";
import { Button, Card, Chip, Skeleton } from "@heroui/react";
import { useState } from "react";
import { useCompany, useScoreBreakdown } from "../hooks/useCompany";
import { PanelErrorCard } from "../components/errors/PanelErrorCard";
import { PriceChart } from "../components/company/PriceChart";
import { FundamentalsGrid } from "../components/company/FundamentalsGrid";
import { FinancialsPanel } from "../components/company/FinancialsPanel";
import { IntrinsicValuePanel } from "../components/company/IntrinsicValuePanel";
import { ScoreBreakdown } from "../components/company/ScoreBreakdown";
import { NewsPanel } from "../components/news/NewsPanel";
import { AnalystPanel } from "../components/company/AnalystPanel";
import { ExecutivesPanel } from "../components/company/ExecutivesPanel";
import { AnalysisTabs } from "../components/company/AnalysisTabs";
import { PeerPanel } from "../components/company/PeerPanel";
import { RankChangeArrow } from "../components/company/RankChangeArrow";
import { ConfidenceBadge } from "../components/dashboard/ConfidenceBadge";
import { TickerAvatar } from "../components/dashboard/RankingTable";
import { GRADE_COLOR } from "../components/charts/chartTheme";
import { ScoreRing } from "../components/ui/ScoreRing";
import { formatCurrency, formatPercent } from "../lib/format";
import {
  addToWatchlist,
  isOnWatchlist,
  removeFromWatchlist,
} from "../lib/watchlist";
import { addCandidate, isCandidate, removeCandidate } from "../lib/candidates";

interface CompanyPageProps {
  ticker: string;
  /** Open the Compare view with these tickers (peer table). */
  onCompare?: (tickers: string[]) => void;
}

/** 52-week range bar with the current price marker. */
function RangeBar({
  low,
  high,
  close,
  currency,
}: {
  low: number;
  high: number;
  close: number;
  currency: string;
}) {
  const pos =
    high > low
      ? Math.max(0, Math.min(100, ((close - low) / (high - low)) * 100))
      : 50;
  return (
    <div className="w-full max-w-xs">
      <div className="text-muted mb-1.5 flex justify-between text-[11px] font-medium tracking-wide uppercase">
        <span>52-week range</span>
        <span className="num">{formatPercent(pos / 100)}</span>
      </div>
      <div
        className="from-danger/50 via-warning/50 to-success/60 relative h-1.5 rounded-full bg-gradient-to-r"
        aria-hidden="true"
      >
        <span
          className="bg-foreground ring-surface absolute top-1/2 size-3 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2"
          style={{ left: `${pos}%` }}
        />
      </div>
      <div className="num text-muted mt-1 flex justify-between text-xs">
        <span>{formatCurrency(low, currency)}</span>
        <span>{formatCurrency(high, currency)}</span>
      </div>
    </div>
  );
}

export function CompanyPage({ ticker, onCompare }: CompanyPageProps) {
  const query = useCompany(ticker);
  const breakdown = useScoreBreakdown(ticker);
  const [onWatchlist, setOnWatchlist] = useState(() => isOnWatchlist(ticker));
  const [candidate, setCandidate] = useState(() => isCandidate(ticker));

  if (query.isLoading) {
    return (
      <div className="flex flex-col gap-6" aria-busy="true">
        <Skeleton className="h-44 rounded-3xl" />
        <div className="grid gap-6 lg:grid-cols-2">
          <Skeleton className="h-96 rounded-2xl" />
          <Skeleton className="h-96 rounded-2xl" />
        </div>
      </div>
    );
  }

  if (query.isError) {
    return (
      <PanelErrorCard
        message={`Could not load the page for ${ticker}. The company may not be in the tracked universe.`}
        correlationId={
          (query.error as { correlationId?: string }).correlationId ?? ""
        }
        onRetry={() => void query.refetch()}
      />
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
    <div className="flex flex-col gap-6">
      {/* Section 1: header with profile + price meta */}
      <Card className="border-border/60 relative overflow-hidden border p-6">
        <div
          className="pointer-events-none absolute -top-24 -right-24 size-72 rounded-full opacity-60 blur-3xl"
          style={{
            background:
              "radial-gradient(circle, var(--hero-glow-1), transparent 70%)",
          }}
          aria-hidden="true"
        />
        <header className="relative flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex min-w-0 items-start gap-4">
            <TickerAvatar ticker={profile.ticker} size="lg" />
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">
                  {profile.name}{" "}
                  <span className="text-muted font-normal">
                    ({profile.ticker})
                  </span>
                </h1>
              </div>
              <div className="text-muted mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
                <span>
                  {profile.exchange ?? "—"} · {profile.sector ?? "Sector N/A"}
                  {profile.industry ? ` · ${profile.industry}` : ""}
                </span>
                {profile.is_sp500 && (
                  <Chip size="sm" variant="soft">
                    S&amp;P 500
                  </Chip>
                )}
                {profile.is_eurostoxx50 && (
                  <Chip size="sm" variant="soft">
                    Euro Stoxx 50
                  </Chip>
                )}
                {profile.is_dax && (
                  <Chip size="sm" variant="soft">
                    DAX
                  </Chip>
                )}
              </div>
              <div className="mt-4 flex flex-wrap items-end gap-x-8 gap-y-4">
                <div className="num">
                  {price.close === null ? (
                    <span
                      className="text-muted text-lg"
                      title={price.reason ?? undefined}
                    >
                      Price N/A
                    </span>
                  ) : (
                    <>
                      <div className="text-3xl font-semibold tracking-tight">
                        {formatCurrency(price.close, profile.currency)}
                      </div>
                      {price.as_of && (
                        <div className="text-muted text-xs">
                          Close · {price.as_of}
                        </div>
                      )}
                    </>
                  )}
                </div>
                {price.close !== null &&
                  price.week_52_low !== null &&
                  price.week_52_high !== null && (
                    <RangeBar
                      low={price.week_52_low}
                      high={price.week_52_high}
                      close={price.close}
                      currency={profile.currency}
                    />
                  )}
              </div>
            </div>
          </div>

          <div className="flex flex-col items-start gap-4 lg:items-end">
            {composite && (
              <div
                className="bg-surface-secondary/70 flex items-center gap-4 rounded-2xl p-3 pr-5"
                data-testid="company-header-score"
              >
                <ScoreRing
                  value={composite.score}
                  size={72}
                  stroke={7}
                  color={GRADE_COLOR[composite.grade] ?? "var(--accent)"}
                >
                  <span className="text-lg font-bold">{composite.grade}</span>
                </ScoreRing>
                <div className="flex flex-col gap-1">
                  <span className="num text-sm">
                    Score{" "}
                    <strong className="text-xl">
                      {composite.score.toFixed(1)}
                    </strong>{" "}
                    <span className="text-muted">({composite.grade})</span>
                  </span>
                  <div className="text-muted flex flex-wrap items-center gap-2 text-xs">
                    <ConfidenceBadge pillars={pillarScores} />
                    <span className="flex items-center gap-1">
                      rank #{composite.rank}{" "}
                      <RankChangeArrow rankChange={composite.rank_change} />
                    </span>
                  </div>
                </div>
              </div>
            )}
            <div className="flex flex-wrap gap-2">
              <Button
                size="sm"
                variant={onWatchlist ? "secondary" : "outline"}
                aria-pressed={onWatchlist}
                data-testid="watchlist-toggle"
                onPress={() => {
                  const next = onWatchlist
                    ? removeFromWatchlist(ticker)
                    : addToWatchlist(ticker);
                  setOnWatchlist(next.includes(ticker.toUpperCase()));
                }}
                className={
                  onWatchlist
                    ? "bg-warning-soft text-warning-soft-foreground"
                    : ""
                }
              >
                {onWatchlist ? (
                  <StarFill className="size-4" />
                ) : (
                  <Star className="size-4" />
                )}
                {onWatchlist ? "On watchlist" : "Add to watchlist"}
              </Button>
              <Button
                size="sm"
                variant={candidate ? "secondary" : "primary"}
                aria-pressed={candidate}
                data-testid="candidate-toggle"
                onPress={() => {
                  const next = candidate
                    ? removeCandidate(ticker)
                    : addCandidate(ticker);
                  setCandidate(next.includes(ticker.toUpperCase()));
                }}
                className={
                  candidate ? "bg-accent-soft text-accent-soft-foreground" : ""
                }
              >
                {candidate ? (
                  <Check className="size-4" />
                ) : (
                  <Briefcase className="size-4" />
                )}
                {candidate
                  ? "Portfolio candidate"
                  : "Add to portfolio candidates"}
              </Button>
            </div>
          </div>
        </header>
      </Card>

      {/* Section 1/2: price chart + fundamentals grid */}
      <div className="grid gap-6 xl:grid-cols-5">
        <div className="xl:col-span-3">
          <PriceChart ticker={profile.ticker} currency={profile.currency} />
        </div>
        <div className="xl:col-span-2">
          <FundamentalsGrid
            metrics={data.fundamentals}
            currency={profile.currency}
            asOf={data.fundamentals_as_of}
          />
        </div>
      </div>

      {/* Annual financial statements (SEC 10-K) */}
      <FinancialsPanel ticker={profile.ticker} />

      {/* Sections 3 + 4: Graham intrinsic value, score breakdown */}
      <div className="grid gap-6 xl:grid-cols-5">
        <div className="xl:col-span-2">
          <IntrinsicValuePanel
            ticker={profile.ticker}
            currency={profile.currency}
          />
        </div>
        <div className="xl:col-span-3">
          <ScoreBreakdown ticker={profile.ticker} />
        </div>
      </div>

      {/* Section 5: news & sentiment */}
      <NewsPanel ticker={profile.ticker} />

      {/* Sections 6 + 7: analysts, executives */}
      <div className="grid gap-6 lg:grid-cols-2">
        <AnalystPanel ticker={profile.ticker} currency={profile.currency} />
        <ExecutivesPanel ticker={profile.ticker} />
      </div>

      {/* Section 8: analysis tabs */}
      <AnalysisTabs ticker={profile.ticker} />

      {/* Section 9: peers */}
      <PeerPanel ticker={profile.ticker} onCompare={onCompare} />
    </div>
  );
}
