/**
 * DashboardPage (P2.12, design §4.2): the ranked dashboard.
 *
 * Uses the P2.9 chart-kit chrome and P2.10 error components throughout —
 * skeletons while loading, PanelErrorCard on failure, freshness banner,
 * CSV export of the current view.
 */
import {
  ArrowDownToLine,
  ArrowRotateRight,
  CircleInfo,
  Clock,
  Star,
  Database,
} from "@gravity-ui/icons";
import {
  Button,
  Card,
  Chip,
  Pagination,
  SearchField,
  Skeleton,
} from "@heroui/react";
import { useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useRanking } from "../hooks/useRanking";
import { useRefreshAnalysis } from "../hooks/useRefreshAnalysis";
import { HELP } from "../content/help";
import { HowToRead } from "../components/charts/HowToRead";
import { PanelErrorCard } from "../components/errors/PanelErrorCard";
import { MlPanel } from "../components/dashboard/MlPanel";
import { PipelinePanel } from "../components/dashboard/PipelinePanel";
import { UniverseScopePanel } from "../components/dashboard/UniverseScopePanel";
import { DashboardInsights } from "../components/dashboard/DashboardInsights";
import { RankingTable } from "../components/dashboard/RankingTable";
import { exportRankingCsvDownload } from "../components/dashboard/csv";
import { EmptyState } from "../components/ui/EmptyState";
import { PageHeader } from "../components/ui/PageHeader";
import { Segmented } from "../components/ui/Segmented";
import { isScoredRow, type RankingRow } from "../api/types";

const VISIBLE_COLUMNS = [
  "ticker",
  "name",
  "price",
  "change1d",
  "score",
  "grade",
  "riskBand",
  "dividendYield",
] as const;

type Universe = "sp500" | "nasdaq100" | "europe" | "all";

const UNIVERSES = [
  { value: "sp500", label: "S&P 500" },
  { value: "nasdaq100", label: "Nasdaq-100" },
  { value: "europe", label: "Europe" },
  { value: "all", label: "All" },
] as const;

interface DashboardPageProps {
  /** Called when the user opens a company page from a ranking row. */
  onOpenCompany?: (ticker: string) => void;
  /** Explicit ticker filter (the watchlist view, F12). */
  tickerFilter?: string[];
  /** Custom empty-state message (e.g. the empty watchlist). */
  emptyMessage?: string;
  /** Page title (defaults to the ranked dashboard). */
  title?: string;
  description?: string;
}

/** Compact list of page numbers with ellipses around the current page. */
function pageWindow(current: number, total: number): (number | "…")[] {
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1);
  const pages = new Set([1, total, current - 1, current, current + 1]);
  const sorted = [...pages]
    .filter((p) => p >= 1 && p <= total)
    .sort((a, b) => a - b);
  const out: (number | "…")[] = [];
  sorted.forEach((p, i) => {
    if (i > 0 && p - (sorted[i - 1] as number) > 1) out.push("…");
    out.push(p);
  });
  return out;
}

function formatComputedAt(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("en-US", {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

/**
 * The main dashboard view: freshness banner, universe selector, ranked
 * table, CSV export.
 */
export function DashboardPage({
  onOpenCompany,
  tickerFilter,
  emptyMessage,
  title = "Ranked dashboard",
  description = "Every company scored on six pillars — value, quality, Graham, ML, sentiment and analysts — and ranked by composite score.",
}: DashboardPageProps = {}) {
  const [universe, setUniverse] = useState<Universe>("sp500");
  const [page, setPage] = useState(1);
  const [query, setQuery] = useState("");
  const queryClient = useQueryClient();
  const refresh = useRefreshAnalysis();
  // An explicitly empty filter (empty watchlist) must NOT fall through to
  // the unfiltered ranking — distinguish "no filter" from "empty filter".
  const filterActive = tickerFilter !== undefined;
  const { data, isLoading, error, refetch } = useRanking({
    page,
    pageSize: 50,
    // The watchlist spans every index; the (hidden) universe selector must not filter it.
    universe: filterActive ? "all" : universe,
    includeUnscored: true,
    ...(filterActive ? { tickers: tickerFilter.join(",") } : {}),
    enabled: !(filterActive && tickerFilter.length === 0),
  });

  const rows: RankingRow[] = useMemo(() => data?.rows ?? [], [data]);
  const visibleRows = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return rows;
    return rows.filter(
      (row) =>
        row.ticker.toLowerCase().includes(q) ||
        row.name.toLowerCase().includes(q) ||
        (row.sector ?? "").toLowerCase().includes(q),
    );
  }, [rows, query]);

  const header = (
    <PageHeader
      eyebrow={filterActive ? "Your list" : "Overview"}
      title={title}
      help={<HowToRead text={HELP.score} />}
      description={description}
      actions={
        <>
          {!filterActive && (
            <Segmented
              aria-label="Universe"
              value={universe}
              options={UNIVERSES}
              onChange={(value) => {
                setUniverse(value);
                setPage(1); // a smaller universe may not have this page
              }}
            />
          )}
          <Button
            size="sm"
            variant="secondary"
            onPress={() =>
              refresh.mutate(undefined, {
                onSuccess: () => {
                  // The job runs in the background; refetch when the user
                  // next looks (staleTime still applies for in-flight views).
                  void queryClient.invalidateQueries({ queryKey: ["ranking"] });
                },
              })
            }
            aria-label="Refresh analysis: re-run the scoring pipeline"
            isDisabled={refresh.isPending}
          >
            <ArrowRotateRight className="size-4" />
            {refresh.isPending ? "Starting…" : "Refresh analysis"}
          </Button>
          <Button
            size="sm"
            variant="secondary"
            onPress={() =>
              exportRankingCsvDownload(
                visibleRows,
                VISIBLE_COLUMNS,
                "ranking.csv",
              )
            }
            aria-label="Export ranking as CSV"
            isDisabled={visibleRows.length === 0}
          >
            <ArrowDownToLine className="size-4" />
            Export CSV
          </Button>
        </>
      }
    />
  );

  // The refresh control lives with the main dashboard only (not the
  // watchlist), and is present in every non-loading branch so a fresh
  // install can start the pipeline from the empty state.
  const pipelinePanel = filterActive ? null : (
    <>
      <UniverseScopePanel />
      <PipelinePanel />
      <MlPanel />
    </>
  );

  if (isLoading) {
    return (
      <div className="flex flex-col gap-6" aria-busy="true">
        {header}
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-28 rounded-2xl" />
          ))}
        </div>
        <Skeleton className="h-96 rounded-2xl" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        {pipelinePanel}
        <PanelErrorCard
          message="Couldn't load the ranking. The data service may be starting up."
          correlationId={
            (error as { correlationId?: string }).correlationId ?? ""
          }
          onRetry={() => void refetch()}
        />
      </div>
    );
  }

  // Empty filter (e.g. empty watchlist): show the empty state immediately,
  // before the loading/rows branches can render the unfiltered universe.
  if (
    (filterActive && tickerFilter.length === 0 && emptyMessage) ||
    (rows.length === 0 && emptyMessage)
  ) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        {pipelinePanel}
        <Card className="border-border/60 border p-2">
          <EmptyState icon={<Star className="size-5" />} height={220}>
            <p className="text-foreground font-medium">{emptyMessage}</p>
          </EmptyState>
        </Card>
      </div>
    );
  }

  // No published scoring run yet (fresh install: the API returns an empty
  // run_id) — an actionable empty state, not a "no match" message. A
  // published run with zero rows for the filter falls through below.
  if (data !== undefined && data.run_id === "" && rows.length === 0) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        {pipelinePanel}
        <Card className="border-border/60 border p-2">
          <EmptyState icon={<Database className="size-5" />} height={220}>
            <p className="text-foreground font-medium">
              {HELP.noScoringRunTitle}
            </p>
            <p className="mt-1">{HELP.noScoringRunBody}</p>
            <p className="text-muted mt-3 text-xs">
              {HELP.noScoringRunCommandHint}
            </p>
            <code className="bg-surface mt-1 inline-block rounded-md px-2 py-1 text-xs">
              {HELP.noScoringRunCommand}
            </code>
          </EmptyState>
        </Card>
      </div>
    );
  }

  const totalPages = data
    ? Math.max(1, Math.ceil(data.total / data.page_size))
    : 1;
  const trimmedQuery = query.trim();
  const hasUnscored = rows.some((row) => !isScoredRow(row));

  return (
    <div className="flex flex-col gap-6">
      {header}
      {pipelinePanel}

      <DashboardInsights
        rows={rows}
        total={data?.scoredTotal ?? data?.total ?? rows.length}
      />

      <Card className="border-border/60 gap-4 border p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold tracking-tight">Rankings</h2>
            {data && data.total > 0 && (
              <>
                <Chip size="sm" variant="soft" color="accent">
                  {data.scoredTotal ?? data.total} scored · {data.total}{" "}
                  companies
                </Chip>
                {data.run_id !== "" && (
                  <span className="text-muted flex items-center gap-1 text-xs">
                    <Clock className="size-3.5" />
                    <span>
                      run {data.run_id} · computed{" "}
                      {formatComputedAt(data.computed_at)}
                    </span>
                  </span>
                )}
              </>
            )}
          </div>
          <SearchField
            aria-label="Filter companies"
            value={query}
            onChange={setQuery}
            className="w-full sm:w-64"
          >
            <SearchField.Group>
              <SearchField.SearchIcon />
              <SearchField.Input placeholder="Filter by ticker, name, sector…" />
              <SearchField.ClearButton />
            </SearchField.Group>
          </SearchField>
        </div>

        {hasUnscored && (
          <p
            role="status"
            className="text-muted bg-surface-secondary flex items-center gap-2 rounded-xl px-3 py-2 text-sm"
          >
            <CircleInfo className="size-4 shrink-0" aria-hidden="true" />
            {HELP.unscoredNote}
          </p>
        )}

        {visibleRows.length === 0 ? (
          <EmptyState height={160}>
            {trimmedQuery && rows.length > 0
              ? `No companies match “${trimmedQuery}” on this page.`
              : HELP.emptyRankingPage}
          </EmptyState>
        ) : (
          <RankingTable
            rows={visibleRows}
            onOpenCompany={onOpenCompany ?? (() => undefined)}
          />
        )}

        {data && data.total > data.page_size && (
          <Pagination className="justify-between" aria-label="Pagination">
            <Pagination.Summary>
              Page {data.page} of {totalPages}
            </Pagination.Summary>
            <Pagination.Content>
              <Pagination.Item>
                <Pagination.Previous
                  isDisabled={page <= 1}
                  onPress={() => setPage((value) => Math.max(1, value - 1))}
                >
                  <Pagination.PreviousIcon />
                  <span>Previous</span>
                </Pagination.Previous>
              </Pagination.Item>
              {pageWindow(page, totalPages).map((p, i) =>
                p === "…" ? (
                  <Pagination.Item key={`e-${i}`}>
                    <Pagination.Ellipsis />
                  </Pagination.Item>
                ) : (
                  <Pagination.Item key={p}>
                    <Pagination.Link
                      isActive={p === page}
                      onPress={() => setPage(p)}
                    >
                      {p}
                    </Pagination.Link>
                  </Pagination.Item>
                ),
              )}
              <Pagination.Item>
                <Pagination.Next
                  isDisabled={page >= totalPages}
                  onPress={() => setPage((value) => value + 1)}
                >
                  <span>Next</span>
                  <Pagination.NextIcon />
                </Pagination.Next>
              </Pagination.Item>
            </Pagination.Content>
          </Pagination>
        )}
      </Card>
    </div>
  );
}
