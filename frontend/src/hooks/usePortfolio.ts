/**
 * usePortfolio — TanStack Query hooks + mutation for the portfolio view
 * (P6.5, design §4.4). The optimize mutation never retries (POST);
 * GETs apply the P2.10 retry semantics via the typed client.
 */
import {
  useMutation,
  useQuery,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";
import { fetchWithRetry } from "../api/client";
import type {
  FrontierResponse,
  OptimizeRequest,
  OptimizeResponse,
  PortfolioDetailResponse,
  PortfolioListResponse,
} from "../api/portfolio";

/** Fetch the saved-portfolios landing list. */
export function usePortfolioList(): UseQueryResult<PortfolioListResponse> {
  return useQuery({
    queryKey: ["portfolio-list"],
    queryFn: async () => {
      const response = await fetchWithRetry("/api/v1/portfolio");
      return (await response.json()) as PortfolioListResponse;
    },
  });
}

/** Fetch one saved portfolio. */
export function usePortfolioDetail(
  portfolioId: string | null,
): UseQueryResult<PortfolioDetailResponse> {
  return useQuery({
    queryKey: ["portfolio-detail", portfolioId],
    queryFn: async () => {
      const response = await fetchWithRetry(
        `/api/v1/portfolio/${encodeURIComponent(portfolioId ?? "")}`,
      );
      return (await response.json()) as PortfolioDetailResponse;
    },
    enabled: portfolioId !== null,
  });
}

/** Fetch the frontier points of a saved portfolio. */
export function usePortfolioFrontier(
  portfolioId: string | null,
): UseQueryResult<FrontierResponse> {
  return useQuery({
    queryKey: ["portfolio-frontier", portfolioId],
    queryFn: async () => {
      const response = await fetchWithRetry(
        `/api/v1/portfolio/${encodeURIComponent(portfolioId ?? "")}/frontier`,
      );
      return (await response.json()) as FrontierResponse;
    },
    enabled: portfolioId !== null,
  });
}

/**
 * Run the optimizer and persist the result. Mutations never retry —
 * a retried POST could double-persist a portfolio.
 */
export function useOptimizePortfolio(): UseMutationResult<
  OptimizeResponse,
  Error,
  OptimizeRequest
> {
  return useMutation({
    mutationFn: async (request: OptimizeRequest) => {
      const response = await fetchWithRetry("/api/v1/portfolio/optimize", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(request),
      });
      return (await response.json()) as OptimizeResponse;
    },
  });
}
