/**
 * useNews — TanStack Query hooks for the company news feed and
 * sentiment series (P4.6).
 *
 * Server state via TanStack Query (no manual useEffect fetching); the
 * typed client applies the P2.10 retry semantics.
 */
import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { fetchWithRetry } from "../api/client";
import type { NewsFeedResponse, SentimentSeriesResponse } from "../api/news";

/** The bounded window values the API accepts (days). */
export const NEWS_WINDOWS = [30, 90, 365] as const;
export type NewsWindow = (typeof NEWS_WINDOWS)[number];

/**
 * Fetch the scored news feed for one company.
 */
export function useNews(
  ticker: string,
  windowDays: NewsWindow = 30,
): UseQueryResult<NewsFeedResponse> {
  return useQuery({
    queryKey: ["news", ticker, windowDays],
    queryFn: async () => {
      const response = await fetchWithRetry(
        `/api/v1/company/${encodeURIComponent(ticker)}/news?window_days=${windowDays}`,
      );
      return (await response.json()) as NewsFeedResponse;
    },
  });
}

/**
 * Fetch the daily sentiment series for one company.
 */
export function useSentimentSeries(
  ticker: string,
  windowDays: NewsWindow = 90,
): UseQueryResult<SentimentSeriesResponse> {
  return useQuery({
    queryKey: ["sentiment-series", ticker, windowDays],
    queryFn: async () => {
      const response = await fetchWithRetry(
        `/api/v1/company/${encodeURIComponent(ticker)}/sentiment-series?window_days=${windowDays}`,
      );
      return (await response.json()) as SentimentSeriesResponse;
    },
  });
}
