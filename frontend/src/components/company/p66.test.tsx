/**
 * P6.6 tests: compare radar chart + the §4.6 cross-view loop.
 *
 * Covers: the six-pillar radar chart in the compare view, the
 * "Add to portfolio candidates" affordance on the company page, and
 * portfolio holding → company page navigation.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ComparePage } from "../../pages/ComparePage";
import { CompanyPage } from "../../pages/CompanyPage";
import { AllocationTable } from "../portfolio/AllocationTable";
import { loadCandidates } from "../../lib/candidates";
import type { CompareResponse } from "../../api/company";
import type { PortfolioHolding } from "../../api/portfolio";

function renderWithClient(ui: ReactElement): void {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

const COMPARE: CompareResponse = {
  tickers: ["AAPL", "MSFT"],
  rows: [
    {
      ticker: "AAPL",
      name: "Apple",
      sector: "Technology",
      currency: "USD",
      composite: { score: 72.5, grade: "B", rank: 1, rank_change: null },
      pillars: {
        ml: 80,
        value: 60,
        quality: 90,
        graham: 55,
        sentiment: 70,
        analysts: 65,
      },
      metrics: [],
    },
    {
      ticker: "MSFT",
      name: "Microsoft",
      sector: "Technology",
      currency: "USD",
      composite: { score: 66.0, grade: "C", rank: 2, rank_change: null },
      pillars: {
        ml: 70,
        value: 50,
        quality: 85,
        graham: 45,
        sentiment: 60,
        analysts: 75,
      },
      metrics: [],
    },
  ],
};

const COMPANY = {
  profile: {
    ticker: "AAPL",
    name: "Apple",
    exchange: "NASDAQ",
    sector: "Technology",
    industry: null,
    currency: "USD",
    is_sp500: true,
    is_eurostoxx50: false,
    is_dax: false,
  },
  price: {
    close: 150.0,
    as_of: "2026-12-19",
    week_52_high: 180.0,
    week_52_low: 120.0,
    reason: null,
  },
  fundamentals_as_of: null,
  fundamentals: [],
};

describe("ComparePage radar chart", () => {
  beforeEach(() => {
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
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("renders the six-pillar radar chart with all tickers", async () => {
    renderWithClient(<ComparePage initialTickers={["AAPL", "MSFT"]} />);
    await waitFor(() => {
      expect(screen.getByTestId("pillar-radar")).toBeTruthy();
    });
    const radar = screen.getByTestId("pillar-radar");
    // All six pillar axes are labeled (never color-only).
    for (const pillar of [
      "ML",
      "Value",
      "Quality",
      "Graham",
      "Sentiment",
      "Analysts",
    ]) {
      expect(radar.textContent).toContain(pillar);
    }
    // Each ticker gets a legend entry.
    expect(radar.textContent).toContain("AAPL");
    expect(radar.textContent).toContain("MSFT");
  });

  it("gives screen-reader users the pillar values, not just a picture", async () => {
    renderWithClient(<ComparePage initialTickers={["AAPL", "MSFT"]} />);
    const chart = await screen.findByRole("img", { name: /pillar scores/i });
    expect(chart).toBeTruthy();
    const table = screen.getByRole("table", {
      name: /pillar scores by company/i,
    });
    expect(table.textContent).toContain("Quality");
    expect(table.textContent).toContain("90");
    expect(table.textContent).toContain("85");
  });
});

describe("cross-view loop", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("allocation table ticker links navigate to the company page", () => {
    const onOpenCompany = vi.fn();
    const holdings: PortfolioHolding[] = [
      {
        ticker: "T01",
        weight: 0.5,
        sector: "Technology",
        risk_contribution: 0.6,
      },
      {
        ticker: "T02",
        weight: 0.5,
        sector: "Healthcare",
        risk_contribution: 0.4,
      },
    ];
    renderWithClient(
      <AllocationTable holdings={holdings} onOpenCompany={onOpenCompany} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "T01" }));
    expect(onOpenCompany).toHaveBeenCalledWith("T01");
  });

  it("company page toggles the portfolio-candidate list (localStorage)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/executives")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                ticker: "AAPL",
                executives: [],
                insider: null,
                reason: null,
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes("/peers")) {
          return Promise.resolve(
            new Response(JSON.stringify({ ticker: "AAPL", peers: [] }), {
              status: 200,
            }),
          );
        }
        if (url.includes("/analysis")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                ticker: "AAPL",
                short_term: {
                  upcoming_earnings: [],
                  sentiment_snapshot: {
                    recency_weighted: 0.2,
                    momentum: null,
                    article_count: 0,
                    low_coverage: true,
                  },
                },
                long_term: { model_votes: [], composite: null },
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes("/prices")) {
          return Promise.resolve(
            new Response(JSON.stringify({ ticker: "AAPL", bars: [] }), {
              status: 200,
            }),
          );
        }
        if (url.includes("/score-breakdown")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                ticker: "AAPL",
                composite: {
                  score: 72.5,
                  grade: "B",
                  rank: 1,
                  rank_change: null,
                  confidence: null,
                },
                pillars: [],
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes("/company/AAPL")) {
          return Promise.resolve(
            new Response(JSON.stringify(COMPANY), { status: 200 }),
          );
        }
        return Promise.resolve(new Response("{}", { status: 404 }));
      }),
    );
    renderWithClient(<CompanyPage ticker="AAPL" />);
    const toggle = await screen.findByTestId("candidate-toggle");
    fireEvent.click(toggle);
    expect(loadCandidates()).toEqual(["AAPL"]);
    expect(screen.getByTestId("candidate-toggle").textContent).toContain(
      "candidate",
    );
    fireEvent.click(screen.getByTestId("candidate-toggle"));
    expect(loadCandidates()).toEqual([]);
  });
});
