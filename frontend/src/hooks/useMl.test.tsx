/**
 * useMl tests: polling only while the initialise run is active, mutations
 * write the returned data into the cache, settings updates are optimistic
 * and the ranking is refreshed when the run ends or the model use changes.
 */
import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { MlStatus } from "../api/ml";
import type { PipelineStatus } from "../api/pipeline";
import { useMl } from "./useMl";

function makeRun(overrides: Partial<PipelineStatus> = {}): PipelineStatus {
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

function makeMl(
  run: Partial<PipelineStatus> = {},
  overrides: Partial<MlStatus> = {},
): MlStatus {
  return {
    settings: { enabled: true, override_gate: false },
    effective: false,
    effective_reason: "No model has been trained yet.",
    model: null,
    run: makeRun(run),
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

describe("useMl", () => {
  beforeEach(() => {
    client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("does not poll while no run is active", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fetchMock = vi.fn(() => Promise.resolve(json(makeMl())));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useMl(), { wrapper });
    await waitFor(() => expect(result.current.status?.run.state).toBe("idle"));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("polls every 1.5 seconds while a run is active", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fetchMock = vi.fn(() =>
      Promise.resolve(json(makeMl({ state: "running", progress: 0.2 }))),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useMl(), { wrapper });
    await waitFor(() =>
      expect(result.current.status?.run.state).toBe("running"),
    );
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_600);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("start POSTs initialize and shows the run as active", async () => {
    const fetchMock = vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
      init?.method === "POST"
        ? Promise.resolve(json(makeRun({ state: "running" }), 202))
        : Promise.resolve(json(makeMl())),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useMl(), { wrapper });
    await waitFor(() => expect(result.current.status?.run.state).toBe("idle"));
    await act(async () => {
      result.current.start();
    });
    await waitFor(() =>
      expect(result.current.status?.run.state).toBe("running"),
    );
    const post = fetchMock.mock.calls.find(
      ([, init]) => init?.method === "POST",
    );
    expect(String(post?.[0])).toBe("/api/v1/ml/initialize");
  });

  it("stop POSTs to the stop endpoint", async () => {
    const fetchMock = vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
      init?.method === "POST"
        ? Promise.resolve(json(makeRun({ state: "stopping" })))
        : Promise.resolve(json(makeMl({ state: "running" }))),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useMl(), { wrapper });
    await waitFor(() =>
      expect(result.current.status?.run.state).toBe("running"),
    );
    await act(async () => {
      result.current.stop();
    });
    await waitFor(() =>
      expect(result.current.status?.run.state).toBe("stopping"),
    );
    const post = fetchMock.mock.calls.find(
      ([, init]) => init?.method === "POST",
    );
    expect(String(post?.[0])).toBe("/api/v1/ml/stop");
  });

  it("exposes the problem detail and resyncs on a 409", async () => {
    let getCalls = 0;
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
      getCalls += 1;
      return Promise.resolve(
        json(makeMl({ state: getCalls > 1 ? "running" : "idle" })),
      );
    });
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useMl(), { wrapper });
    await waitFor(() => expect(result.current.status?.run.state).toBe("idle"));
    await act(async () => {
      result.current.start();
    });
    await waitFor(() =>
      expect(result.current.actionError).toBe("A run is already active."),
    );
    await waitFor(() =>
      expect(result.current.status?.run.state).toBe("running"),
    );
  });

  it("reports a generic error for network failures", async () => {
    const fetchMock = vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
      init?.method === "POST"
        ? Promise.reject(new TypeError("Failed to fetch"))
        : Promise.resolve(json(makeMl())),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useMl(), { wrapper });
    await waitFor(() => expect(result.current.status?.run.state).toBe("idle"));
    await act(async () => {
      result.current.start();
    });
    await waitFor(() => expect(result.current.actionError).not.toBeNull());
    expect(result.current.actionError).not.toContain("Failed to fetch");
  });

  it("saves settings optimistically and PUTs the body", async () => {
    let resolvePut: (response: Response) => void = () => undefined;
    const fetchMock = vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
      init?.method === "PUT"
        ? new Promise<Response>((resolve) => {
            resolvePut = resolve;
          })
        : Promise.resolve(json(makeMl())),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useMl(), { wrapper });
    await waitFor(() => expect(result.current.status?.run.state).toBe("idle"));
    await act(async () => {
      result.current.saveSettings({ enabled: false, override_gate: true });
    });
    await waitFor(() =>
      expect(result.current.status?.settings).toEqual({
        enabled: false,
        override_gate: true,
      }),
    );
    const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(String(put?.[0])).toBe("/api/v1/ml/settings");
    expect(JSON.parse(String(put?.[1]?.body))).toEqual({
      enabled: false,
      override_gate: true,
    });
    await act(async () => {
      resolvePut(
        json(
          makeMl(
            {},
            {
              settings: { enabled: false, override_gate: true },
              effective_reason: "Turned off by you.",
            },
          ),
        ),
      );
    });
    await waitFor(() =>
      expect(result.current.status?.effective_reason).toBe(
        "Turned off by you.",
      ),
    );
  });

  it("rolls the settings back when saving fails", async () => {
    const fetchMock = vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
      init?.method === "PUT"
        ? Promise.resolve(json({}, 500))
        : Promise.resolve(json(makeMl())),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useMl(), { wrapper });
    await waitFor(() => expect(result.current.status?.run.state).toBe("idle"));
    await act(async () => {
      result.current.saveSettings({ enabled: false, override_gate: false });
    });
    await waitFor(() => expect(result.current.actionError).not.toBeNull());
    await waitFor(() =>
      expect(result.current.status?.settings.enabled).toBe(true),
    );
  });

  describe("cache invalidation", () => {
    const isInvalidated = (key: unknown[]): boolean =>
      client.getQueryState(key)?.isInvalidated === true;

    function seed(): void {
      client.setQueryData(["ranking", { page: 1 }], { run_id: "a" });
      client.setQueryData(["company", "AAPL"], { ticker: "AAPL" });
      client.setQueryData(["portfolio-list"], []);
    }

    it("refreshes the ranking when the run ends", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const responses = [
        makeMl({ state: "running" }),
        makeMl({ state: "completed" }),
      ];
      vi.stubGlobal(
        "fetch",
        vi.fn(() =>
          Promise.resolve(
            json(responses.shift() ?? makeMl({ state: "completed" })),
          ),
        ),
      );
      seed();
      const { result } = renderHook(() => useMl(), { wrapper });
      await waitFor(() =>
        expect(result.current.status?.run.state).toBe("running"),
      );
      expect(isInvalidated(["ranking", { page: 1 }])).toBe(false);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1_600);
      });
      await waitFor(() =>
        expect(result.current.status?.run.state).toBe("completed"),
      );
      expect(isInvalidated(["ranking", { page: 1 }])).toBe(true);
      expect(isInvalidated(["company", "AAPL"])).toBe(true);
      expect(isInvalidated(["portfolio-list"])).toBe(false);
    });

    it("refreshes the ranking after the model use setting is saved", async () => {
      vi.stubGlobal(
        "fetch",
        vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
          Promise.resolve(
            json(
              init?.method === "PUT"
                ? makeMl(
                    {},
                    { settings: { enabled: false, override_gate: false } },
                  )
                : makeMl(),
            ),
          ),
        ),
      );
      seed();
      const { result } = renderHook(() => useMl(), { wrapper });
      await waitFor(() =>
        expect(result.current.status?.run.state).toBe("idle"),
      );
      await act(async () => {
        result.current.saveSettings({ enabled: false, override_gate: false });
      });
      await waitFor(() =>
        expect(isInvalidated(["ranking", { page: 1 }])).toBe(true),
      );
    });
  });
});
