/**
 * useRanking tests: snake_case API fields map to the camelCase row shape.
 */
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useRanking } from "./useRanking";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const BASE_ROW = {
  name: "Apple",
  sector: "Technology",
  currency: "USD",
  score: 72.5,
  grade: "B",
  rank: 1,
  pillars: { value: 80 },
};

function stubRanking(
  rows: unknown[],
  extra: Record<string, unknown> = {},
): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn(() =>
    Promise.resolve(
      new Response(
        JSON.stringify({
          run_id: "run-1",
          computed_at: "2026-12-22T00:00:00Z",
          total: rows.length,
          page: 1,
          page_size: 50,
          rows,
          ...extra,
        }),
        { status: 200 },
      ),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("useRanking", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("maps snake_case risk_band, annualized_vol, and dividend_yield to the row shape", async () => {
    stubRanking([
      {
        ...BASE_ROW,
        ticker: "AAPL",
        rank_change: 2,
        risk_band: "High",
        annualized_vol: 0.41,
        dividend_yield: 0.005,
      },
    ]);
    const { result } = renderHook(() => useRanking(), { wrapper });
    await waitFor(() => {
      expect(result.current.data).toBeDefined();
    });
    const row = result.current.data?.rows[0];
    expect(row?.rankChange).toBe(2);
    expect(row?.riskBand).toBe("High");
    expect(row?.annualizedVol).toBe(0.41);
    expect(row?.dividendYield).toBe(0.005);
  });

  it("maps a null risk_band to undefined and keeps null numeric fields null", async () => {
    stubRanking([
      {
        ...BASE_ROW,
        ticker: "AAPL",
        rank_change: null,
        risk_band: null,
        annualized_vol: null,
        dividend_yield: null,
      },
    ]);
    const { result } = renderHook(() => useRanking(), { wrapper });
    await waitFor(() => {
      expect(result.current.data).toBeDefined();
    });
    const row = result.current.data?.rows[0];
    expect(row?.riskBand).toBeUndefined();
    expect(row?.annualizedVol).toBeNull();
    expect(row?.dividendYield).toBeNull();
  });

  it("keeps the previous page's data while a new page loads", async () => {
    stubRanking([{ ...BASE_ROW, ticker: "AAPL" }]);
    const { result, rerender } = renderHook(
      ({ page }: { page: number }) => useRanking({ page }),
      { wrapper, initialProps: { page: 1 } },
    );
    await waitFor(() => {
      expect(result.current.data).toBeDefined();
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise<Response>(() => undefined)),
    );
    rerender({ page: 2 });
    expect(result.current.data?.rows[0]?.ticker).toBe("AAPL");
    expect(result.current.isPlaceholderData).toBe(true);
  });

  it("sends include_unscored=true when includeUnscored is set", async () => {
    const fetchMock = stubRanking([{ ...BASE_ROW, ticker: "AAPL" }]);
    const { result } = renderHook(() => useRanking({ includeUnscored: true }), {
      wrapper,
    });
    await waitFor(() => {
      expect(result.current.data).toBeDefined();
    });
    expect(String(fetchMock.mock.calls[0]?.[0])).toContain(
      "include_unscored=true",
    );
  });

  it("does not send include_unscored by default", async () => {
    const fetchMock = stubRanking([{ ...BASE_ROW, ticker: "AAPL" }]);
    const { result } = renderHook(() => useRanking(), { wrapper });
    await waitFor(() => {
      expect(result.current.data).toBeDefined();
    });
    expect(String(fetchMock.mock.calls[0]?.[0])).not.toContain(
      "include_unscored",
    );
  });

  it("maps price, change_1d, price_date and scored to camelCase", async () => {
    stubRanking(
      [
        {
          ...BASE_ROW,
          ticker: "AAPL",
          price: 201.5,
          change_1d: 0.012,
          price_date: "2026-12-24",
          scored: true,
        },
      ],
      { scored_total: 1 },
    );
    const { result } = renderHook(() => useRanking(), { wrapper });
    await waitFor(() => {
      expect(result.current.data).toBeDefined();
    });
    const row = result.current.data?.rows[0];
    expect(row?.price).toBe(201.5);
    expect(row?.change1d).toBe(0.012);
    expect(row?.priceDate).toBe("2026-12-24");
    expect(row?.scored).toBe(true);
    expect(result.current.data?.scoredTotal).toBe(1);
  });

  it("keeps an unscored row's score, grade and rank null", async () => {
    stubRanking(
      [
        {
          name: "Newco",
          sector: null,
          currency: "EUR",
          ticker: "NEW",
          score: null,
          grade: null,
          rank: null,
          pillars: {},
          price: 10,
          change_1d: null,
          price_date: "2026-12-24",
          scored: false,
        },
      ],
      { run_id: "", computed_at: "", scored_total: 0 },
    );
    const { result } = renderHook(() => useRanking(), { wrapper });
    await waitFor(() => {
      expect(result.current.data).toBeDefined();
    });
    const row = result.current.data?.rows[0];
    expect(row?.score).toBeNull();
    expect(row?.grade).toBeNull();
    expect(row?.rank).toBeNull();
    expect(row?.scored).toBe(false);
    expect(row?.change1d).toBeNull();
    expect(result.current.data?.scoredTotal).toBe(0);
  });

  it("treats a row with a score as scored when the flag is absent", async () => {
    stubRanking([{ ...BASE_ROW, ticker: "AAPL" }]);
    const { result } = renderHook(() => useRanking(), { wrapper });
    await waitFor(() => {
      expect(result.current.data).toBeDefined();
    });
    expect(result.current.data?.rows[0]?.scored).toBe(true);
    expect(result.current.data?.rows[0]?.price).toBeNull();
    expect(result.current.data?.rows[0]?.change1d).toBeNull();
    expect(result.current.data?.rows[0]?.priceDate).toBeNull();
  });
});
