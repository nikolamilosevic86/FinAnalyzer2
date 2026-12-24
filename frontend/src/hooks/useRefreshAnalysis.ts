/**
 * useRefreshAnalysis — triggers the scoring pipeline from the UI.
 *
 * POSTs the bounded `scoring` scope to the admin refresh endpoint (design
 * §7.2); the backend starts the job in the background and returns 202.
 * Mutations never retry (P2.10): a retried POST could double-start a job.
 */
import { useMutation, type UseMutationResult } from "@tanstack/react-query";
import { fetchWithRetry } from "../api/client";

/** Response of POST /admin/refresh (app.api.admin.RefreshResponse). */
export interface RefreshResponse {
  scope: string;
  job: string;
  status: string;
}

/**
 * Start a background scoring run (syncs + scoring) server-side.
 *
 * The mutation resolves as soon as the job is *started* (202), not when
 * it finishes — poll the ranking or reload to see the new scores.
 */
export function useRefreshAnalysis(): UseMutationResult<
  RefreshResponse,
  Error,
  void
> {
  return useMutation({
    mutationFn: async () => {
      const response = await fetchWithRetry(
        "/api/v1/admin/refresh?scope=scoring",
        { method: "POST" },
      );
      return (await response.json()) as RefreshResponse;
    },
  });
}
