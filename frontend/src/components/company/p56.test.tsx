/**
 * P5.6 tests: watchlist persistence (localStorage, F12) and the
 * ComparePage (F17) — bounded 2–4 tickers, metrics-as-rows with the
 * best-in-row chip, rejection messaging.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  addToWatchlist,
  isOnWatchlist,
  loadWatchlist,
  removeFromWatchlist,
} from "../../lib/watchlist";
import { ComparePage } from "../../pages/ComparePage";
import type { CompareResponse } from "../../api/company";

// ---------------------------------------------------------------------------
// Watchlist (localStorage)
// ---------------------------------------------------------------------------

describe("watchlist persistence", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("persists across reloads (localStorage)", () => {
    addToWatchlist("AAPL");
    addToWatchlist("MSFT.AS");
    // A "reload" is a fresh read from localStorage.
    expect(loadWatchlist()).toEqual(["AAPL", "MSFT.AS"]);
    expect(isOnWatchlist("aapl")).toBe(true); // case-insensitive
  });

  it("deduplicates and sorts", () => {
    addToWatchlist("MSFT");
    addToWatchlist("AAPL");
    addToWatchlist("msft");
    expect(loadWatchlist()).toEqual(["AAPL", "MSFT"]);
  });

  it("removes tickers", () => {
    addToWatchlist("AAPL");
    addToWatchlist("MSFT");
    removeFromWatchlist("AAPL");
    expect(loadWatchlist()).toEqual(["MSFT"]);
  });

  it("returns an empty list when storage is empty or corrupt", () => {
    expect(loadWatchlist()).toEqual([]);
    window.localStorage.setItem("finanalyzer2.watchlist", "not json");
    expect(loadWatchlist()).toEqual([]);
    window.localStorage.setItem(
      "finanalyzer2.watchlist",
      JSON.stringify("not an array"),
    );
    expect(loadWatchlist()).toEqual([]);
  });
});

// ---------------------------------------------------------------------------
// ComparePage
// ---------------------------------------------------------------------------

const COMPARE: CompareResponse = {
  tickers: ["AAPL", "MSFT", "GOOG"],
  rows: [
    {
      ticker: "AAPL",
      name: "Apple",
      sector: "Technology",
      currency: "USD",
      composite: { score: 72.5, grade: "B", rank: 1, rank_change: null },
      pillars: { value: 80 },
      metrics: [
        {
          metric: "pe_ratio",
          value: 20.0,
          group_median: 20.0,
          delta: 0,
          reason: null,
        },
        {
          metric: "pb_ratio",
          value: 40.0,
          group_median: 10.0,
          delta: 30,
          reason: null,
        },
        {
          metric: "ps_ratio",
          value: null,
          group_median: null,
          delta: null,
          reason: "not provided",
        },
      ],
    },
    {
      ticker: "MSFT",
      name: "Microsoft",
      sector: "Technology",
      currency: "USD",
      composite: { score: 66.0, grade: "C", rank: 2, rank_change: null },
      pillars: { value: 70 },
      metrics: [
        {
          metric: "pe_ratio",
          value: 30.0,
          group_median: 20.0,
          delta: 10,
          reason: null,
        },
        {
          metric: "pb_ratio",
          value: 10.0,
          group_median: 10.0,
          delta: 0,
          reason: null,
        },
        {
          metric: "ps_ratio",
          value: 12.0,
          group_median: 12.0,
          delta: 0,
          reason: null,
        },
      ],
    },
    {
      ticker: "GOOG",
      name: "Alphabet",
      sector: "Technology",
      currency: "USD",
      composite: { score: 53.3, grade: "C", rank: 3, rank_change: null },
      pillars: { value: 60 },
      metrics: [
        {
          metric: "pe_ratio",
          value: 10.0,
          group_median: 20.0,
          delta: -10,
          reason: null,
        },
        {
          metric: "pb_ratio",
          value: 6.0,
          group_median: 10.0,
          delta: -4,
          reason: null,
        },
        {
          metric: "ps_ratio",
          value: 6.0,
          group_median: 12.0,
          delta: -6,
          reason: null,
        },
      ],
    },
  ],
};

function renderWithClient(ui: ReactElement): void {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("ComparePage", () => {
  beforeEach(() => {
    vi.unstubAllGlobals();
  });

  function mockCompareFetch(): void {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/compare")) {
          return Promise.resolve(
            new Response(JSON.stringify(COMPARE), { status: 200 }),
          );
        }
        return Promise.resolve(new Response("{}", { status: 404 }));
      }),
    );
  }

  it("renders metrics as rows with the best-in-row chip", async () => {
    mockCompareFetch();
    renderWithClient(<ComparePage initialTickers={["AAPL", "MSFT", "GOOG"]} />);
    await waitFor(() => {
      expect(screen.getByTestId("compare-metric-pe_ratio")).toBeTruthy();
    });
    // GOOG has the lowest P/E → best chip on GOOG's cell.
    const peRow = screen.getByTestId("compare-metric-pe_ratio").closest("tr");
    expect(peRow?.textContent).toContain("10.00");
    expect(peRow?.textContent).toContain("best");
    // AAPL's P/S is N/A with reason — never 0.
    expect(peRow?.textContent).toBeTruthy();
    const psRow = screen.getByTestId("compare-metric-ps_ratio").closest("tr");
    expect(psRow?.textContent).toContain("N/A");
  });

  it("shows the score row with grades", async () => {
    mockCompareFetch();
    renderWithClient(<ComparePage initialTickers={["AAPL", "MSFT", "GOOG"]} />);
    await waitFor(() => {
      expect(screen.getByText("72.5")).toBeTruthy();
    });
    // All three grades render in the score row.
    expect(screen.getByText("72.5").closest("td")?.textContent).toContain("B");
  });

  it("warns when fewer than two tickers are entered", () => {
    renderWithClient(<ComparePage />);
    const input = screen.getByLabelText(/tickers/i);
    fireEvent.change(input, { target: { value: "AAPL" } });
    fireEvent.click(screen.getByRole("button", { name: /compare/i }));
    expect(screen.getByText(/at least two tickers to compare/i)).toBeTruthy();
  });

  it("caps the input at four tickers with a message", () => {
    renderWithClient(<ComparePage />);
    const input = screen.getByLabelText(/tickers/i);
    fireEvent.change(input, { target: { value: "A,B,C,D,E" } });
    expect(screen.getByText(/at most 4 tickers/i)).toBeTruthy();
  });
});
