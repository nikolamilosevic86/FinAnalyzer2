/**
 * useRefreshAnalysis tests: the mutation POSTs the bounded scoring scope
 * and never retries (a retried refresh could double-start a job).
 */
import { renderHook, waitFor, act } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useRefreshAnalysis } from "./useRefreshAnalysis";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function stubFetch(status: number, body: unknown): ReturnType<typeof vi.fn> {
  return vi.fn(() =>
    Promise.resolve(new Response(JSON.stringify(body), { status })),
  );
}

describe("useRefreshAnalysis", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("POSTs the scoring scope to the admin refresh endpoint", async () => {
    const fetchMock = stubFetch(202, {
      scope: "scoring",
      job: "scoring_run",
      status: "started",
    });
    vi.stubGlobal("fetch", fetchMock);

    const { result } = renderHook(() => useRefreshAnalysis(), { wrapper });

    act(() => {
      result.current.mutate();
    });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/admin/refresh?scope=scoring");
    expect(init.method).toBe("POST");
    expect(result.current.data).toEqual({
      scope: "scoring",
      job: "scoring_run",
      status: "started",
    });
  });

  it("does not retry a failed refresh (mutations never auto-retry)", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        new Response(
          JSON.stringify({
            type: "https://finanalyzer2.dev/errors/provider-unavailable",
            title: "Data source temporarily unavailable",
            detail: "Job could not start.",
            status: 503,
          }),
          { status: 503 },
        ),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    const { result } = renderHook(() => useRefreshAnalysis(), { wrapper });

    act(() => {
      result.current.mutate();
    });

    await waitFor(() => expect(result.current.isError).toBe(true));
    // Exactly one attempt — no backoff retries for a mutation.
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("surfaces the problem+json detail as the error message", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve(
          new Response(
            JSON.stringify({
              type: "https://finanalyzer2.dev/errors/internal",
              title: "Internal Server Error",
              detail: "Scoring run failed to start.",
              status: 500,
            }),
            { status: 500 },
          ),
        ),
      ),
    );

    const { result } = renderHook(() => useRefreshAnalysis(), { wrapper });

    act(() => {
      result.current.mutate();
    });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error?.message).toContain(
      "Scoring run failed to start.",
    );
  });
});
