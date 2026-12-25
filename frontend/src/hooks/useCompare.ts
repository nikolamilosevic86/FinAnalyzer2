/**
 * useCompare — TanStack Query hook for the compare view (P5.6, F17).
 */
import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { fetchWithRetry } from "../api/client";
import type { CompareResponse } from "../api/company";

/**
 * Fetch the side-by-side comparison for 2–4 tickers.
 */
export function useCompare(tickers: string[]): UseQueryResult<CompareResponse> {
  return useQuery({
    queryKey: ["compare", tickers],
    queryFn: async () => {
      const query = new URLSearchParams({ tickers: tickers.join(",") });
      const response = await fetchWithRetry(
        `/api/v1/compare?${query.toString()}`,
      );
      return (await response.json()) as CompareResponse;
    },
    enabled: tickers.length >= 2 && tickers.length <= 4,
  });
}
