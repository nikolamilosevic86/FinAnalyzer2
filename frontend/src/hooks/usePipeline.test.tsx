/**
 * usePipeline tests: polling only while a run is active, mutations write
 * the returned status into the cache, and published runs / terminal
 * transitions invalidate the ranking (and company) queries.
 */
import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { PipelineStatus } from "../api/pipeline";
import { usePipeline } from "./usePipeline";

function makeStatus(overrides: Partial<PipelineStatus> = {}): PipelineStatus {
  return {
    state: "idle",
    run_id: null,
    started_at: null,
    finished_at: null,
    current_stage: null,
    message: "",
    progress: 0,
    published_runs: 0,
    last_error: null,
    stages: [],
    ...overrides,
  };
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status });
}

let client: QueryClient;

function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

describe("usePipeline", () => {
  beforeEach(() => {
    client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("does not poll while the pipeline is idle", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fetchMock = vi.fn(() => Promise.resolve(json(makeStatus())));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => usePipeline(), { wrapper });
    await waitFor(() => expect(result.current.status?.state).toBe("idle"));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("polls every 2 seconds while a run is active", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fetchMock = vi.fn(() =>
      Promise.resolve(json(makeStatus({ state: "running", progress: 0.2 }))),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => usePipeline(), { wrapper });
    await waitFor(() => expect(result.current.status?.state).toBe("running"));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_100);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("stops polling once the run reaches a terminal state", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const responses = [
      makeStatus({ state: "running" }),
      makeStatus({ state: "completed" }),
    ];
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        json(responses.shift() ?? makeStatus({ state: "completed" })),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => usePipeline(), { wrapper });
    await waitFor(() => expect(result.current.status?.state).toBe("running"));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_100);
    });
    await waitFor(() => expect(result.current.status?.state).toBe("completed"));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["start", "/api/v1/pipeline/start", "running"],
    ["pause", "/api/v1/pipeline/pause", "pausing"],
    ["resume", "/api/v1/pipeline/resume", "running"],
    ["stop", "/api/v1/pipeline/stop", "stopping"],
  ] as const)(
    "%s POSTs to its endpoint and caches the returned status",
    async (action, url, nextState) => {
      const fetchMock = vi.fn(
        (_input: RequestInfo | URL, init?: RequestInit) => {
          if (init?.method === "POST") {
            return Promise.resolve(json(makeStatus({ state: nextState }), 202));
          }
          return Promise.resolve(json(makeStatus()));
        },
      );
      vi.stubGlobal("fetch", fetchMock);
      const { result } = renderHook(() => usePipeline(), { wrapper });
      await waitFor(() => expect(result.current.status?.state).toBe("idle"));
      await act(async () => {
        result.current[action]();
      });
      await waitFor(() => expect(result.current.status?.state).toBe(nextState));
      const post = fetchMock.mock.calls.find(
        ([, init]) => init?.method === "POST",
      );
      expect(String(post?.[0])).toBe(url);
    },
  );

  it("exposes a short error message and resyncs when an action gets a 409", async () => {
    let statusCalls = 0;
    const fetchMock = vi.fn((_input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === "POST") {
        return Promise.resolve(
          json(
            {
              type: "https://finanalyzer2.dev/errors/conflict",
              title: "Conflict",
              detail: "A run is already active.",
              status: 409,
            },
            409,
          ),
        );
      }
      statusCalls += 1;
      return Promise.resolve(
        json(makeStatus({ state: statusCalls > 1 ? "running" : "idle" })),
      );
    });
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => usePipeline(), { wrapper });
    await waitFor(() => expect(result.current.status?.state).toBe("idle"));
    await act(async () => {
      result.current.start();
    });
    await waitFor(() =>
      expect(result.current.actionError).toBe("A run is already active."),
    );
    await waitFor(() => expect(result.current.status?.state).toBe("running"));
  });

  it("reports a generic action error for network failures", async () => {
    const fetchMock = vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
      init?.method === "POST"
        ? Promise.reject(new TypeError("Failed to fetch"))
        : Promise.resolve(json(makeStatus())),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => usePipeline(), { wrapper });
    await waitFor(() => expect(result.current.status?.state).toBe("idle"));
    await act(async () => {
      result.current.start();
    });
    await waitFor(() => expect(result.current.actionError).not.toBeNull());
    expect(result.current.actionError).not.toContain("Failed to fetch");
  });

  describe("cache invalidation", () => {
    function setup(responses: PipelineStatus[]) {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      vi.stubGlobal(
        "fetch",
        vi.fn(() =>
          Promise.resolve(
            json(
              responses.length > 1
                ? (responses.shift() as PipelineStatus)
                : (responses[0] as PipelineStatus),
            ),
          ),
        ),
      );
      client.setQueryData(["ranking", { page: 1 }], { run_id: "a" });
      client.setQueryData(["company", "AAPL"], { ticker: "AAPL" });
      client.setQueryData(["company-prices", "AAPL", 365], []);
      client.setQueryData(["portfolio-list"], []);
      client.setQueryData(["ml"], { effective: true });
      client.setQueryData(["news", "AAPL", 30], { items: [] });
      client.setQueryData(["sentiment-series", "AAPL", 90], { points: [] });
      client.setQueryData(["compare", "AAPL,MSFT"], { rows: [] });
      return renderHook(() => usePipeline(), { wrapper });
    }

    const isInvalidated = (key: unknown[]): boolean =>
      client.getQueryState(key)?.isInvalidated === true;

    it("invalidates ranking and company queries when published_runs changes", async () => {
      const { result } = setup([
        makeStatus({ state: "running", published_runs: 0 }),
        makeStatus({ state: "running", published_runs: 1 }),
      ]);
      await waitFor(() => expect(result.current.status?.state).toBe("running"));
      expect(isInvalidated(["ranking", { page: 1 }])).toBe(false);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2_100);
      });
      await waitFor(() =>
        expect(result.current.status?.published_runs).toBe(1),
      );
      expect(isInvalidated(["ranking", { page: 1 }])).toBe(true);
      expect(isInvalidated(["company", "AAPL"])).toBe(true);
      expect(isInvalidated(["company-prices", "AAPL", 365])).toBe(true);
      expect(isInvalidated(["ml"])).toBe(true); // the full run retrains the model
      // The run also downloads news, rescoring sentiment and the compare metrics.
      expect(isInvalidated(["news", "AAPL", 30])).toBe(true);
      expect(isInvalidated(["sentiment-series", "AAPL", 90])).toBe(true);
      expect(isInvalidated(["compare", "AAPL,MSFT"])).toBe(true);
      expect(isInvalidated(["portfolio-list"])).toBe(false);
    });

    it("invalidates on the transition into a terminal state", async () => {
      const { result } = setup([
        makeStatus({ state: "running" }),
        makeStatus({ state: "stopped" }),
      ]);
      await waitFor(() => expect(result.current.status?.state).toBe("running"));
      expect(isInvalidated(["ranking", { page: 1 }])).toBe(false);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2_100);
      });
      await waitFor(() => expect(result.current.status?.state).toBe("stopped"));
      expect(isInvalidated(["ranking", { page: 1 }])).toBe(true);
    });

    const stage = (done: number): PipelineStatus["stages"] => [
      {
        name: "prices",
        label: "Prices",
        status: "running",
        done,
        total: 100,
        failed: 0,
      },
      {
        name: "statements",
        label: "Statements",
        status: "running",
        done: 5,
        total: 100,
        failed: 0,
      },
    ];

    it("invalidates only ranking queries when stage progress advances", async () => {
      const { result } = setup([
        makeStatus({ state: "running", stages: stage(10) }),
        makeStatus({ state: "running", stages: stage(20) }),
      ]);
      await waitFor(() => expect(result.current.status?.state).toBe("running"));
      expect(isInvalidated(["ranking", { page: 1 }])).toBe(false);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2_100);
      });
      await waitFor(() =>
        expect(result.current.status?.stages[0]?.done).toBe(20),
      );
      expect(isInvalidated(["ranking", { page: 1 }])).toBe(true);
      expect(isInvalidated(["company", "AAPL"])).toBe(false);
    });

    it("does not invalidate when the stage counts are unchanged between polls", async () => {
      const { result } = setup([
        makeStatus({ state: "running", progress: 0.1, stages: stage(10) }),
        makeStatus({ state: "running", progress: 0.2, stages: stage(10) }),
      ]);
      await waitFor(() => expect(result.current.status?.state).toBe("running"));
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2_100);
      });
      await waitFor(() => expect(result.current.status?.progress).toBe(0.2));
      expect(isInvalidated(["ranking", { page: 1 }])).toBe(false);
    });

    it("refetches the ranking at most once per poll", async () => {
      const { result } = setup([
        makeStatus({ state: "running", stages: stage(10) }),
        makeStatus({ state: "running", stages: stage(20) }),
      ]);
      const spy = vi.spyOn(client, "invalidateQueries");
      await waitFor(() => expect(result.current.status?.state).toBe("running"));
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2_100);
      });
      await waitFor(() =>
        expect(result.current.status?.stages[0]?.done).toBe(20),
      );
      const resultInvalidations = spy.mock.calls.filter(
        ([filters]) => filters?.predicate !== undefined,
      );
      expect(resultInvalidations).toHaveLength(1);
    });

    it("does not invalidate when nothing changed between polls", async () => {
      const { result } = setup([
        makeStatus({ state: "running", published_runs: 2, progress: 0.1 }),
        makeStatus({ state: "running", published_runs: 2, progress: 0.3 }),
      ]);
      await waitFor(() => expect(result.current.status?.state).toBe("running"));
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2_100);
      });
      await waitFor(() => expect(result.current.status?.progress).toBe(0.3));
      expect(isInvalidated(["ranking", { page: 1 }])).toBe(false);
    });
  });
});
