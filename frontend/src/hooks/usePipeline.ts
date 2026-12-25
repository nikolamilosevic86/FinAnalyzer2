/**
 * usePipeline — TanStack Query hook for the "Refresh all data" pipeline.
 *
 * Polls the status every 2 s while a run is in flight (and not at all
 * otherwise), exposes start/pause/resume/stop mutations that write the
 * returned status straight into the query cache, and invalidates the
 * ranking and company queries whenever new results were published or the
 * run ended. While a run is active the ranking is also refreshed whenever
 * the stage progress advances, so downloaded data (e.g. prices) shows up
 * without a manual reload.
 */
import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import {
  fetchPipelineStatus,
  isActiveState,
  isTerminalState,
  postPipelineAction,
  type PipelineAction,
  type PipelineStatus,
} from "../api/pipeline";
import { ApiError } from "../api/errors";

/** Query key of the pipeline status. */
export const PIPELINE_QUERY_KEY = ["pipeline"] as const;

/** Polling interval while a run is in flight. */
export const PIPELINE_POLL_INTERVAL_MS = 2000;

const GENERIC_ACTION_ERROR =
  "Couldn't reach the data service. Please try again in a moment.";

/** Query-key prefixes of server state that depends on the scoring run. */
const RESULT_QUERY_PREFIXES = [
  "ranking",
  "company",
  "ml",
  "news",
  "sentiment-series",
  "compare",
] as const;

/** Query-key prefixes refreshed while a run is still downloading data. */
const RANKING_QUERY_PREFIXES = ["ranking"] as const;

/**
 * Whether `next` carries newly published results compared with `prev`:
 * a higher published-run count, or a transition into a terminal state.
 */
export function hasNewResults(
  prev: PipelineStatus | undefined,
  next: PipelineStatus,
): boolean {
  if (prev === undefined) return false;
  if (next.published_runs !== prev.published_runs) return true;
  return isTerminalState(next.state) && !isTerminalState(prev.state);
}

/**
 * Whether the overall stage progress (sum of items done across stages)
 * changed since `prev` — i.e. new data may have been stored.
 */
export function hasStageProgress(
  prev: PipelineStatus | undefined,
  next: PipelineStatus,
): boolean {
  if (prev === undefined) return false;
  const sum = (status: PipelineStatus): number =>
    status.stages.reduce((total, stage) => total + stage.done, 0);
  return sum(next) !== sum(prev);
}

/** Invalidate the queries whose key head matches one of the prefixes. */
function invalidatePrefixes(
  queryClient: QueryClient,
  prefixes: readonly string[],
): void {
  void queryClient.invalidateQueries({
    predicate: ({ queryKey }) => {
      const head = queryKey[0];
      return (
        typeof head === "string" &&
        prefixes.some(
          (prefix) => head === prefix || head.startsWith(`${prefix}-`),
        )
      );
    },
  });
}

/**
 * Refresh what the new status makes stale: everything once results were
 * published (or the run ended), otherwise only the ranking while an
 * active run advances — so downloaded data shows up as it arrives. At
 * most one invalidation per status update.
 */
function invalidateForStatus(
  queryClient: QueryClient,
  prev: PipelineStatus | undefined,
  next: PipelineStatus,
): void {
  if (hasNewResults(prev, next)) {
    invalidatePrefixes(queryClient, RESULT_QUERY_PREFIXES);
  } else if (isActiveState(next.state) && hasStageProgress(prev, next)) {
    invalidatePrefixes(queryClient, RANKING_QUERY_PREFIXES);
  }
}

/** Short user-facing text for a failed action (never raw exception text). */
function describeActionError(error: unknown): string {
  return error instanceof ApiError ? error.detail : GENERIC_ACTION_ERROR;
}

/** Pipeline status plus the control actions. */
export interface UsePipelineResult {
  /** Latest status; undefined until the first response (or on error). */
  status: PipelineStatus | undefined;
  /** True when the status query itself failed. */
  isStatusError: boolean;
  /** True while a control request is in flight. */
  isActionPending: boolean;
  /** Short message for the last failed control request, else null. */
  actionError: string | null;
  start: () => void;
  pause: () => void;
  resume: () => void;
  stop: () => void;
}

/**
 * Observe and control the data-refresh pipeline.
 */
export function usePipeline(): UsePipelineResult {
  const queryClient = useQueryClient();

  const query = useQuery({
    queryKey: PIPELINE_QUERY_KEY,
    queryFn: async () => {
      const previous =
        queryClient.getQueryData<PipelineStatus>(PIPELINE_QUERY_KEY);
      const next = await fetchPipelineStatus();
      invalidateForStatus(queryClient, previous, next);
      return next;
    },
    refetchInterval: (q) =>
      isActiveState(q.state.data?.state) ? PIPELINE_POLL_INTERVAL_MS : false,
  });

  const mutation = useMutation({
    mutationFn: (action: PipelineAction) => postPipelineAction(action),
    onSuccess: (next) => {
      const previous =
        queryClient.getQueryData<PipelineStatus>(PIPELINE_QUERY_KEY);
      queryClient.setQueryData(PIPELINE_QUERY_KEY, next);
      invalidateForStatus(queryClient, previous, next);
    },
    onError: () => {
      // e.g. 409: the server state differs from what we showed — resync.
      void queryClient.invalidateQueries({ queryKey: PIPELINE_QUERY_KEY });
    },
  });

  const { mutate } = mutation;
  return {
    status: query.data,
    isStatusError: query.isError && query.data === undefined,
    isActionPending: mutation.isPending,
    actionError: mutation.isError ? describeActionError(mutation.error) : null,
    start: () => mutate("start"),
    pause: () => mutate("pause"),
    resume: () => mutate("resume"),
    stop: () => mutate("stop"),
  };
}
