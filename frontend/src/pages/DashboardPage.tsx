/**
 * DashboardPage (P2.12, design §4.2): the ranked dashboard.
 *
 * Uses the P2.9 chart-kit chrome and P2.10 error components throughout —
 * skeletons while loading, PanelErrorCard on failure, freshness banner,
 * CSV export of the current view.
 */
import { useState } from "react";
import { useRanking } from "../hooks/useRanking";
import { HELP } from "../content/help";
import { HowToRead } from "../components/charts/HowToRead";
import { PanelErrorCard } from "../components/errors/PanelErrorCard";
import { RankingTable } from "../components/dashboard/RankingTable";
import { exportRankingCsvDownload } from "../components/dashboard/csv";
import type { RankingRow } from "../api/types";

const VISIBLE_COLUMNS = [
  "ticker",
  "name",
  "score",
  "grade",
  "riskBand",
  "dividendYield",
] as const;

interface DashboardPageProps {
  /** Called when the user opens a company page from a ranking row. */
  onOpenCompany?: (ticker: string) => void;
  /** Explicit ticker filter (the watchlist view, F12). */
  tickerFilter?: string[];
  /** Custom empty-state message (e.g. the empty watchlist). */
  emptyMessage?: string;
}

/**
 * The main dashboard view: freshness banner, universe selector, ranked
 * table, CSV export.
 */
export function DashboardPage({
  onOpenCompany,
  tickerFilter,
  emptyMessage,
}: DashboardPageProps = {}) {
  const [universe, setUniverse] = useState<"sp500" | "europe" | "all">("sp500");
  const [page, setPage] = useState(1);
  // An explicitly empty filter (empty watchlist) must NOT fall through to
  // the unfiltered ranking — distinguish "no filter" from "empty filter".
  const filterActive = tickerFilter !== undefined;
  const { data, isLoading, error, refetch } = useRanking({
    page,
    pageSize: 50,
    universe,
    ...(filterActive ? { tickers: tickerFilter.join(",") } : {}),
    enabled: !(filterActive && tickerFilter.length === 0),
  });

  if (isLoading) {
    return (
      <div className="p-4" aria-busy="true">
        <div className="h-8 w-64 rounded-medium bg-default-100 motion-safe:animate-pulse" />
        <div className="mt-4 h-96 rounded-medium bg-default-100 motion-safe:animate-pulse" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="p-4">
        <PanelErrorCard
          message="Couldn't load the ranking. The data service may be starting up."
          correlationId={(error as { correlationId?: string }).correlationId ?? ""}
          onRetry={() => void refetch()}
        />
      </div>
    );
  }

  const rows: RankingRow[] = data?.rows ?? [];

  // Empty filter (e.g. empty watchlist): show the empty state immediately,
  // before the loading/rows branches can render the unfiltered universe.
  if (filterActive && tickerFilter.length === 0 && emptyMessage) {
    return (
      <div className="p-4">
        <p className="rounded-medium border-1 border-default-200 bg-content1 p-6 text-small text-default-500">
          {emptyMessage}
        </p>
      </div>
    );
  }

  if (rows.length === 0 && emptyMessage) {
    return (
      <div className="p-4">
        <p className="rounded-medium border-1 border-default-200 bg-content1 p-6 text-small text-default-500">
          {emptyMessage}
        </p>
      </div>
    );
  }

  return (
    <div className="p-4">
      <header className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h1 className="text-large font-semibold">Ranked dashboard</h1>
          <HowToRead text={HELP.score} />
        </div>
        <div className="flex items-center gap-2">
          <label className="text-small text-default-600" htmlFor="universe-select">
            Universe
          </label>
          <select
            id="universe-select"
            value={universe}
            onChange={(event) => {
              setUniverse(event.target.value as "sp500" | "europe" | "all");
              setPage(1); // a smaller universe may not have this page
            }}
            className="rounded-small border-1 border-default-300 bg-content1 px-2 py-1 text-small"
          >
            <option value="sp500">S&amp;P 500</option>
            <option value="europe">Europe</option>
            <option value="all">All</option>
          </select>
          <button
            type="button"
            onClick={() =>
              exportRankingCsvDownload(rows, VISIBLE_COLUMNS, "ranking.csv")
            }
            className="rounded-small border-1 border-default-300 px-3 py-1 text-small hover:bg-default-100"
            aria-label="Export ranking as CSV"
          >
            Export CSV
          </button>
        </div>
      </header>

      {data && data.total > 0 && (
        <p className="mb-2 text-tiny text-default-500">
          {data.total} companies · run {data.run_id} · computed {data.computed_at}
        </p>
      )}

      <RankingTable rows={rows} onOpenCompany={onOpenCompany ?? (() => undefined)} />

      {data && data.total > data.page_size && (
        <nav className="mt-3 flex items-center gap-2" aria-label="Pagination">
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => setPage((value) => Math.max(1, value - 1))}
            className="rounded-small border-1 border-default-300 px-3 py-1 text-small disabled:opacity-40"
          >
            Previous
          </button>
          <span className="text-small text-default-600">
            Page {data.page} of {Math.ceil(data.total / data.page_size)}
          </span>
          <button
            type="button"
            disabled={page >= Math.ceil(data.total / data.page_size)}
            onClick={() => setPage((value) => value + 1)}
            className="rounded-small border-1 border-default-300 px-3 py-1 text-small disabled:opacity-40"
          >
            Next
          </button>
        </nav>
      )}
    </div>
  );
}
