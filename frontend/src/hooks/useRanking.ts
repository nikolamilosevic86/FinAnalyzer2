/**
 * useRanking — TanStack Query hook for the ranked dashboard (P2.12).
 *
 * Server state via TanStack Query (no manual useEffect fetching); the
 * typed client applies the P2.10 retry semantics (GETs retry 502/503/504).
 */
import {
  keepPreviousData,
  useQuery,
  type UseQueryResult,
} from "@tanstack/react-query";
import { fetchWithRetry } from "../api/client";
import type { RankingResponse, RankingRow } from "../api/types";

export interface RankingParams {
  page?: number;
  pageSize?: number;
  sector?: string;
  minScore?: number;
  universe?: "sp500" | "nasdaq100" | "europe" | "all";
  tickers?: string;
  /** Also return companies that have prices but no score yet. */
  includeUnscored?: boolean;
}

/** Raw ranking row as emitted by the API (snake_case extras). */
type RawRankingRow = Omit<RankingRow, "riskBand"> & {
  riskBand?: RankingRow["riskBand"] | null;
  rank_change?: number | null;
  risk_band?: RankingRow["riskBand"] | null;
  annualized_vol?: number | null;
  dividend_yield?: number | null;
  change_1d?: number | null;
  price_date?: string | null;
};

/**
 * Map one API row to the UI row shape.
 *
 * Unscored rows keep a null score, grade and rank; price fields default
 * to null (N/A) rather than a fabricated 0.
 *
 * A null/absent risk band stays absent (rendered as N/A with reason);
 * annualized volatility and dividend yield (decimal fractions) keep null
 * so the table can show N/A rather than a fabricated 0.
 */
function toRankingRow(row: RankingRow): RankingRow {
  const {
    rank_change,
    risk_band,
    annualized_vol,
    dividend_yield,
    change_1d,
    price_date,
    riskBand: camelBand,
    ...rest
  } = row as RawRankingRow;
  const riskBand = camelBand ?? risk_band ?? null;
  const score = rest.score ?? null;
  return {
    ...rest,
    score,
    grade: rest.grade ?? null,
    rank: rest.rank ?? null,
    scored: rest.scored ?? score !== null,
    price: rest.price ?? null,
    change1d: rest.change1d ?? change_1d ?? null,
    priceDate: rest.priceDate ?? price_date ?? null,
    rankChange: rest.rankChange ?? rank_change ?? null,
    annualizedVol: rest.annualizedVol ?? annualized_vol ?? null,
    dividendYield: rest.dividendYield ?? dividend_yield ?? null,
    ...(riskBand !== null ? { riskBand } : {}),
  };
}

function buildQuery(params: RankingParams): string {
  const search = new URLSearchParams();
  if (params.page !== undefined) search.set("page", String(params.page));
  if (params.pageSize !== undefined)
    search.set("page_size", String(params.pageSize));
  if (params.sector) search.set("sector", params.sector);
  if (params.minScore !== undefined)
    search.set("min_score", String(params.minScore));
  if (params.universe) search.set("universe", params.universe);
  if (params.tickers) search.set("tickers", params.tickers);
  if (params.includeUnscored) search.set("include_unscored", "true");
  const query = search.toString();
  return query ? `?${query}` : "";
}

/**
 * Fetch the ranked dashboard for the latest published run.
 *
 * ``enabled: false`` skips the query entirely — used by the watchlist
 * view so an explicitly empty filter renders the empty state without
 * fetching the unfiltered universe.
 */
export function useRanking(
  params: RankingParams & { enabled?: boolean } = {},
): UseQueryResult<RankingResponse> {
  const { enabled = true, ...rest } = params;
  return useQuery({
    queryKey: ["ranking", rest],
    queryFn: async () => {
      const response = await fetchWithRetry(
        `/api/v1/ranking${buildQuery(rest)}`,
      );
      const body = (await response.json()) as RankingResponse;
      // The API emits snake_case fields; the UI reads camelCase.
      return {
        ...body,
        scoredTotal: body.scored_total ?? body.total,
        rows: (body.rows ?? []).map(toRankingRow),
      };
    },
    enabled,
    // Keep the table on screen while a page change or a pipeline-driven
    // refresh refetches, instead of flickering to a skeleton.
    placeholderData: keepPreviousData,
  });
}
