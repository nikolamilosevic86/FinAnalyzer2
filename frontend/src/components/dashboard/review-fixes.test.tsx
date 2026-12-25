/**
 * Review-fix regression tests (post-implementation review).
 *
 * Covers: the empty-watchlist empty state (must not render the whole
 * universe), universe-change page reset, and the wizard's new
 * cross-field validation.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DashboardPage } from "../../pages/DashboardPage";
import { defaultParams, validateParams } from "../../lib/portfolioWizard";
import type { RankingResponse } from "../../api/types";

function renderWithClient(ui: ReactElement): void {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

const RANKING: RankingResponse = {
  run_id: "run-1",
  computed_at: "2026-12-22T00:00:00Z",
  total: 2,
  page: 1,
  page_size: 50,
  rows: [
    {
      ticker: "AAPL",
      name: "Apple",
      sector: "Technology",
      currency: "USD",
      score: 72.5,
      grade: "B",
      rank: 1,
      pillars: { value: 80 },
    },
    {
      ticker: "MSFT",
      name: "Microsoft",
      sector: "Technology",
      currency: "USD",
      score: 66.0,
      grade: "C",
      rank: 2,
      pillars: { value: 70 },
    },
  ],
};

describe("DashboardPage empty-filter handling", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/ranking")) {
          return Promise.resolve(
            new Response(JSON.stringify(RANKING), { status: 200 }),
          );
        }
        return Promise.resolve(new Response("{}", { status: 404 }));
      }),
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows the empty state for an explicitly empty filter, not the universe", async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/ranking")) {
        return Promise.resolve(
          new Response(JSON.stringify(RANKING), { status: 200 }),
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });
    vi.stubGlobal("fetch", fetchMock);
    renderWithClient(
      <DashboardPage
        onOpenCompany={() => undefined}
        tickerFilter={[]}
        emptyMessage="Your watchlist is empty — open a company page and add it."
      />,
    );
    // The empty message renders immediately, without fetching the ranking.
    await waitFor(() => {
      expect(screen.getByText(/watchlist is empty/i)).toBeTruthy();
    });
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.queryByText("AAPL")).toBeNull();
  });

  it("asks for every index when filtering to the watchlist", async () => {
    const urls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        urls.push(String(input));
        return Promise.resolve(
          new Response(JSON.stringify(RANKING), { status: 200 }),
        );
      }),
    );
    renderWithClient(
      <DashboardPage
        onOpenCompany={() => undefined}
        tickerFilter={["SAP.DE"]}
      />,
    );
    await waitFor(() =>
      expect(urls.some((u) => u.includes("/ranking"))).toBe(true),
    );
    const ranking = urls.find((u) => u.includes("/ranking")) ?? "";
    // A starred DAX name must not be hidden behind the default S&P 500 filter.
    expect(ranking).toContain("universe=all");
  });

  it("still renders rows when the filter has tickers", async () => {
    renderWithClient(
      <DashboardPage onOpenCompany={() => undefined} tickerFilter={["AAPL"]} />,
    );
    await waitFor(() => {
      expect(screen.getByText("AAPL")).toBeTruthy();
    });
  });
});

describe("DashboardPage empty ranking vs search miss", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  function stubRanking(body: RankingResponse): void {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve(new Response(JSON.stringify(body), { status: 200 })),
      ),
    );
  }

  it("explains that no scoring run is published when the API returns zero rows", async () => {
    stubRanking({ ...RANKING, run_id: "", total: 0, rows: [] });
    renderWithClient(<DashboardPage onOpenCompany={() => undefined} />);
    await waitFor(() => {
      expect(
        screen.getByText(/no scoring run has been published yet/i),
      ).toBeTruthy();
    });
    expect(screen.getByText(/admin\/refresh\?scope=scoring/)).toBeTruthy();
    expect(screen.queryByText(/no companies match/i)).toBeNull();
  });

  it("does not claim a missing scoring run when a published run has no rows for the filter", async () => {
    stubRanking({ ...RANKING, total: 0, rows: [] });
    renderWithClient(<DashboardPage onOpenCompany={() => undefined} />);
    await waitFor(() => {
      expect(screen.getByText(/no companies on this page/i)).toBeTruthy();
    });
    expect(
      screen.queryByText(/no scoring run has been published yet/i),
    ).toBeNull();
  });

  it("shows the search-miss message only for a non-empty query on a populated page", async () => {
    stubRanking(RANKING);
    renderWithClient(<DashboardPage onOpenCompany={() => undefined} />);
    await waitFor(() => {
      expect(screen.getByText("AAPL")).toBeTruthy();
    });
    await userEvent.type(
      screen.getByRole("searchbox", { name: /filter companies/i }),
      "zzz",
    );
    await waitFor(() => {
      expect(
        screen.getByText(/no companies match “zzz” on this page/i),
      ).toBeTruthy();
    });
    expect(
      screen.queryByText(/no scoring run has been published yet/i),
    ).toBeNull();
  });
});

describe("portfolioWizard cross-field validation", () => {
  it("rejects min_weight above max_weight", () => {
    // 20 names make the reachability rule pass (0.25 × 20 ≥ 1), so the
    // only error is the min>max cross-field violation.
    const errors = validateParams({
      ...defaultParams(),
      nAssets: 20,
      minWeight: 0.06,
      maxWeight: 0.05,
    });
    expect(errors.minWeight).toContain("cannot exceed");
  });

  it("enforces the declared gamma maximum", () => {
    const errors = validateParams({ ...defaultParams(), gamma: 25 });
    expect(errors.gamma).toBeDefined();
  });

  it("accepts valid cross-field combinations", () => {
    expect(
      validateParams({ ...defaultParams(), minWeight: 0.02, maxWeight: 0.25 }),
    ).toEqual({});
  });
});
