/**
 * useCompany — TanStack Query hooks for the company page (P5.4).
 *
 * Server state via TanStack Query (no manual useEffect fetching); the
 * typed client applies the P2.10 retry semantics.
 */
import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { fetchWithRetry } from "../api/client";
import type {
  AnalystsResponse,
  AnalysisResponse,
  CompanyResponse,
  ExecutivesResponse,
  FinancialsResponse,
  IntrinsicValueResponse,
  PeersResponse,
  PricesResponse,
  ScoreBreakdownResponse,
} from "../api/company";

/** Bounded price-window values the API accepts (days). */
/** 1825 = 5 years, 3650 = 10 years of daily history. */
export const PRICE_WINDOWS = [30, 90, 365, 1825, 3650] as const;
export type PriceWindow = (typeof PRICE_WINDOWS)[number];

function encoded(ticker: string): string {
  return encodeURIComponent(ticker);
}

/** Fetch the company profile + fundamentals with sector comparison. */
export function useCompany(ticker: string): UseQueryResult<CompanyResponse> {
  return useQuery({
    queryKey: ["company", ticker],
    queryFn: async () => {
      const response = await fetchWithRetry(
        `/api/v1/company/${encoded(ticker)}`,
      );
      return (await response.json()) as CompanyResponse;
    },
  });
}

/**
 * Fetch daily OHLCV bars for the price chart. The previous window's data
 * (same ticker only) stays on screen while a longer window loads.
 */
export function useCompanyPrices(
  ticker: string,
  days: PriceWindow = 365,
): UseQueryResult<PricesResponse> {
  return useQuery({
    queryKey: ["company-prices", ticker, days],
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[1] === ticker ? previous : undefined,
    queryFn: async () => {
      const response = await fetchWithRetry(
        `/api/v1/company/${encoded(ticker)}/prices?days=${days}`,
      );
      return (await response.json()) as PricesResponse;
    },
  });
}

/** Fetch the latest analyst consensus snapshot. */
export function useCompanyAnalysts(
  ticker: string,
): UseQueryResult<AnalystsResponse> {
  return useQuery({
    queryKey: ["company-analysts", ticker],
    queryFn: async () => {
      const response = await fetchWithRetry(
        `/api/v1/company/${encoded(ticker)}/analysts`,
      );
      return (await response.json()) as AnalystsResponse;
    },
  });
}

/** Fetch the latest Graham intrinsic-value computation. */
export function useIntrinsicValue(
  ticker: string,
): UseQueryResult<IntrinsicValueResponse> {
  return useQuery({
    queryKey: ["company-intrinsic-value", ticker],
    queryFn: async () => {
      const response = await fetchWithRetry(
        `/api/v1/company/${encoded(ticker)}/intrinsic-value`,
      );
      return (await response.json()) as IntrinsicValueResponse;
    },
  });
}

/** Fetch officers + the six-month insider net. */
export function useExecutives(
  ticker: string,
): UseQueryResult<ExecutivesResponse> {
  return useQuery({
    queryKey: ["company-executives", ticker],
    queryFn: async () => {
      const response = await fetchWithRetry(
        `/api/v1/company/${encoded(ticker)}/executives`,
      );
      return (await response.json()) as ExecutivesResponse;
    },
  });
}

/** Fetch same-sector peers with composite scores. */
export function usePeers(ticker: string): UseQueryResult<PeersResponse> {
  return useQuery({
    queryKey: ["company-peers", ticker],
    queryFn: async () => {
      const response = await fetchWithRetry(
        `/api/v1/company/${encoded(ticker)}/peers`,
      );
      return (await response.json()) as PeersResponse;
    },
  });
}

/** Fetch the six-pillar score breakdown with raw inputs. */
export function useScoreBreakdown(
  ticker: string,
): UseQueryResult<ScoreBreakdownResponse> {
  return useQuery({
    queryKey: ["company-breakdown", ticker],
    queryFn: async () => {
      const response = await fetchWithRetry(
        `/api/v1/company/${encoded(ticker)}/score-breakdown`,
      );
      return (await response.json()) as ScoreBreakdownResponse;
    },
  });
}

/** Fetch the structured short/long-term analysis payloads. */
export function useCompanyAnalysis(
  ticker: string,
): UseQueryResult<AnalysisResponse> {
  return useQuery({
    queryKey: ["company-analysis", ticker],
    queryFn: async () => {
      const response = await fetchWithRetry(
        `/api/v1/company/${encoded(ticker)}/analysis`,
      );
      return (await response.json()) as AnalysisResponse;
    },
  });
}

/** Fetch the annual SEC statement periods (newest-first, up to 5). */
export function useFinancials(
  ticker: string,
): UseQueryResult<FinancialsResponse> {
  return useQuery({
    queryKey: ["company-financials", ticker],
    queryFn: async () => {
      const response = await fetchWithRetry(
        `/api/v1/company/${encoded(ticker)}/financials`,
      );
      return (await response.json()) as FinancialsResponse;
    },
  });
}
