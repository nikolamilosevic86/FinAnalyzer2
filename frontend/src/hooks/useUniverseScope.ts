/**
 * useUniverseScope — TanStack Query hook for the analysis scope.
 *
 * Reads the scope and exposes a mutation that writes the server's answer into
 * the cache. Rankings are invalidated after a change because the set of
 * analysed companies (and so the next run) differs.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api/errors";
import {
  fetchUniverseScope,
  updateUniverseScope,
  type UniverseScope,
  type UniverseScopeStatus,
} from "../api/universe";

/** Query key of the analysis scope. */
export const UNIVERSE_SCOPE_QUERY_KEY = ["universe-scope"] as const;

const GENERIC_ERROR =
  "Couldn't reach the data service. Please try again in a moment.";

/** Scope status plus the action to change it. */
export interface UseUniverseScopeResult {
  /** Latest status; undefined until the first response (or on error). */
  status: UniverseScopeStatus | undefined;
  isPending: boolean;
  /** Short message for the last failed change, else null. */
  error: string | null;
  setScope: (scope: UniverseScope) => void;
}

/** Observe and change the analysis scope. */
export function useUniverseScope(): UseUniverseScopeResult {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: UNIVERSE_SCOPE_QUERY_KEY,
    queryFn: fetchUniverseScope,
  });
  const mutation = useMutation({
    mutationFn: updateUniverseScope,
    onSuccess: (next) => {
      queryClient.setQueryData(UNIVERSE_SCOPE_QUERY_KEY, next);
      void queryClient.invalidateQueries({ queryKey: ["ranking"] });
    },
    onError: () => {
      void queryClient.invalidateQueries({
        queryKey: UNIVERSE_SCOPE_QUERY_KEY,
      });
    },
  });
  const { mutate } = mutation;
  return {
    status: query.data,
    isPending: mutation.isPending,
    error: mutation.isError
      ? mutation.error instanceof ApiError
        ? mutation.error.detail
        : GENERIC_ERROR
      : null,
    setScope: (scope) => mutate(scope),
  };
}
