/**
 * usePipeline — TanStack Query hook for the "Refresh all data" pipeline.
 *
 * Polls the status every 2 s while a run is in flight (and not at all
 * otherwise), exposes start/pause/resume/stop mutations that write the
 * returned status straight into the query cache, and invalidates the
 * ranking and company queries whenever new results were published or the
 * run ended — so the dashboard fills in without a manual reload.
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
const RESULT_QUERY_PREFIXES = ["ranking", "company"] as const;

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

/** Invalidate the ranking and every company-prefixed query. */
function invalidateResults(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({
    predicate: ({ queryKey }) => {
      const head = queryKey[0];
      return (
        typeof head === "string" &&
        RESULT_QUERY_PREFIXES.some(
          (prefix) => head === prefix || head.startsWith(`${prefix}-`),
        )
      );
    },
  });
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
      if (hasNewResults(previous, next)) invalidateResults(queryClient);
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
      if (hasNewResults(previous, next)) invalidateResults(queryClient);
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
