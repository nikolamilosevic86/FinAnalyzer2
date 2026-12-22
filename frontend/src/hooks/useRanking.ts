/**
 * useRanking — TanStack Query hook for the ranked dashboard (P2.12).
 *
 * Server state via TanStack Query (no manual useEffect fetching); the
 * typed client applies the P2.10 retry semantics (GETs retry 502/503/504).
 */
import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { fetchWithRetry } from "../api/client";
import type { RankingResponse, RankingRow } from "../api/types";

export interface RankingParams {
  page?: number;
  pageSize?: number;
  sector?: string;
  minScore?: number;
  universe?: "sp500" | "europe" | "all";
  tickers?: string;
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
      // The API emits snake_case `rank_change`; the UI reads `rankChange`.
      return {
        ...body,
        rows: (body.rows ?? []).map((row) => {
          const raw = row as RankingRow & { rank_change?: number | null };
          return {
            ...row,
            rankChange: raw.rankChange ?? raw.rank_change ?? null,
          };
        }),
      };
    },
    enabled,
  });
}
