/**
 * useMl — TanStack Query hook for the ML model panel.
 *
 * Polls the ML status every 1.5 s while the initialise run is in flight
 * (and not at all otherwise), exposes start/stop mutations that write the
 * returned run into the query cache, and a settings mutation that updates
 * the cache optimistically. The ranking and company queries are
 * invalidated when a run ends or the use-the-model setting changes, so
 * scores refresh without a reload.
 */
import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import {
  fetchMlStatus,
  initializeMl,
  stopMlRun,
  updateMlSettings,
  type MlSettings,
  type MlStatus,
} from "../api/ml";
import { ApiError } from "../api/errors";
import { isActiveState, type PipelineStatus } from "../api/pipeline";
import { hasNewResults } from "./usePipeline";

/** Query key of the ML status. */
export const ML_QUERY_KEY = ["ml"] as const;

/** Polling interval while the initialise run is in flight. */
export const ML_POLL_INTERVAL_MS = 1500;

const GENERIC_ERROR =
  "Couldn't reach the data service. Please try again in a moment.";

/** Query-key prefixes of server state that depends on the ML pillar. */
const RESULT_QUERY_PREFIXES = ["ranking", "company"] as const;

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

/** Refresh the scores when a run ended or published new results. */
function invalidateForRun(
  queryClient: QueryClient,
  prev: MlStatus | undefined,
  next: PipelineStatus,
): void {
  if (hasNewResults(prev?.run, next)) invalidateResults(queryClient);
}

function describeError(error: unknown): string {
  return error instanceof ApiError ? error.detail : GENERIC_ERROR;
}

/** ML status plus the initialise / stop / settings actions. */
export interface UseMlResult {
  /** Latest status; undefined until the first response (or on error). */
  status: MlStatus | undefined;
  /** True when the status query itself failed. */
  isStatusError: boolean;
  /** True while a start/stop request is in flight. */
  isActionPending: boolean;
  /** Short message for the last failed request, else null. */
  actionError: string | null;
  start: () => void;
  stop: () => void;
  saveSettings: (settings: MlSettings) => void;
}

/**
 * Observe and control the ML model.
 */
export function useMl(): UseMlResult {
  const queryClient = useQueryClient();

  const query = useQuery({
    queryKey: ML_QUERY_KEY,
    queryFn: async () => {
      const previous = queryClient.getQueryData<MlStatus>(ML_QUERY_KEY);
      const next = await fetchMlStatus();
      invalidateForRun(queryClient, previous, next.run);
      return next;
    },
    refetchInterval: (q) =>
      isActiveState(q.state.data?.run.state) ? ML_POLL_INTERVAL_MS : false,
  });

  const runMutation = useMutation({
    mutationFn: (action: "start" | "stop") =>
      action === "start" ? initializeMl() : stopMlRun(),
    onSuccess: (run) => {
      const previous = queryClient.getQueryData<MlStatus>(ML_QUERY_KEY);
      if (previous !== undefined) {
        queryClient.setQueryData<MlStatus>(ML_QUERY_KEY, { ...previous, run });
      }
      invalidateForRun(queryClient, previous, run);
    },
    onError: () => {
      // e.g. 409: the server state differs from what we showed — resync.
      void queryClient.invalidateQueries({ queryKey: ML_QUERY_KEY });
    },
  });

  const settingsMutation = useMutation({
    mutationFn: updateMlSettings,
    onMutate: async (settings) => {
      await queryClient.cancelQueries({ queryKey: ML_QUERY_KEY });
      const previous = queryClient.getQueryData<MlStatus>(ML_QUERY_KEY);
      if (previous !== undefined) {
        queryClient.setQueryData<MlStatus>(ML_QUERY_KEY, {
          ...previous,
          settings,
        });
      }
      return { previous };
    },
    onSuccess: (next) => {
      queryClient.setQueryData(ML_QUERY_KEY, next);
      invalidateResults(queryClient);
    },
    onError: (_error, _settings, context) => {
      if (context?.previous !== undefined) {
        queryClient.setQueryData(ML_QUERY_KEY, context.previous);
      }
      void queryClient.invalidateQueries({ queryKey: ML_QUERY_KEY });
    },
  });

  const { mutate: runMutate } = runMutation;
  const { mutate: settingsMutate } = settingsMutation;
  const failure = runMutation.isError
    ? runMutation.error
    : settingsMutation.isError
      ? settingsMutation.error
      : null;
  return {
    status: query.data,
    isStatusError: query.isError && query.data === undefined,
    isActionPending: runMutation.isPending,
    actionError: failure === null ? null : describeError(failure),
    start: () => runMutate("start"),
    stop: () => runMutate("stop"),
    saveSettings: (settings) => settingsMutate(settings),
  };
}
