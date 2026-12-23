/**
 * P6.5 tests: the portfolio wizard + results (design §4.4, J5).
 *
 * Covers: parameter validation blocks invalid input client-side, the
 * optimize mutation renders the allocation table / frontier / risk
 * contributions / correlation heatmap / explanation, the blocked state
 * names the shortfall, and the CSV export downloads the allocation.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PortfolioPage } from "./PortfolioPage";
import type { OptimizeResponse } from "../api/portfolio";

function renderWithClient(ui: ReactElement): void {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

const OPTIMIZE_OK: OptimizeResponse = {
  portfolio_id: "pf-test1234",
  status: "ok",
  weights: { T01: 0.4, T02: 0.35, T03: 0.25 },
  metrics: {
    exp_return: 0.0821,
    exp_vol: 0.1432,
    sharpe: 0.5733,
    effective_n: 2.87,
  },
  frontier: [
    {
      kind: "min_vol",
      exp_return: 0.06,
      exp_vol: 0.12,
      sharpe: 0.5,
      weights: { T01: 0.5, T02: 0.3, T03: 0.2 },
    },
    {
      kind: "max_sharpe",
      exp_return: 0.0821,
      exp_vol: 0.1432,
      sharpe: 0.5733,
      weights: { T01: 0.4, T02: 0.35, T03: 0.25 },
    },
    {
      kind: "user",
      exp_return: 0.0821,
      exp_vol: 0.1432,
      sharpe: 0.5733,
      weights: { T01: 0.4, T02: 0.35, T03: 0.25 },
    },
  ],
  explanation:
    "The optimizer selected 3 names from the scored pool. Largest positions: T01 40.0%, T02 35.0%, T03 25.0%. Model estimates, not advice.",
  binding_constraints: ["max_weight: T01 at 40%"],
  dropped: [],
  fx_rates_used: { EURUSD: 1.08 },
  holdings: [
    {
      ticker: "T01",
      weight: 0.4,
      sector: "Technology",
      risk_contribution: 0.55,
    },
    {
      ticker: "T02",
      weight: 0.35,
      sector: "Healthcare",
      risk_contribution: 0.3,
    },
    {
      ticker: "T03",
      weight: 0.25,
      sector: "Technology",
      risk_contribution: 0.15,
    },
  ],
  correlation: {
    tickers: ["T01", "T02", "T03"],
    matrix: [
      [1, 0.3, 0.5],
      [0.3, 1, 0.2],
      [0.5, 0.2, 1],
    ],
  },
};

function mockOptimizeFetch(
  response: unknown,
  status = 200,
): ReturnType<typeof vi.fn> {
  return vi.fn((input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes("/portfolio/optimize")) {
      return Promise.resolve(
        new Response(JSON.stringify(response), { status }),
      );
    }
    if (url.includes("/portfolio") && !url.includes("optimize")) {
      // Saved-portfolios landing list (empty).
      return Promise.resolve(
        new Response(JSON.stringify({ portfolios: [] }), { status: 200 }),
      );
    }
    return Promise.resolve(new Response("{}", { status: 404 }));
  });
}

describe("PortfolioPage wizard", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", mockOptimizeFetch(OPTIMIZE_OK));
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("blocks invalid parameters client-side before calling the API", async () => {
    const fetchMock = mockOptimizeFetch(OPTIMIZE_OK);
    vi.stubGlobal("fetch", fetchMock);
    renderWithClient(<PortfolioPage />);
    // 4 names is below the floor of 5.
    fireEvent.change(screen.getByLabelText(/number of names/i), {
      target: { value: "4" },
    });
    fireEvent.click(screen.getByRole("button", { name: /optimize/i }));
    await waitFor(() => {
      expect(screen.getByText(/between 5 and 50/i)).toBeTruthy();
    });
    expect(fetchMock).not.toHaveBeenCalledWith(
      expect.stringContaining("/portfolio/optimize"),
      expect.anything(),
    );
  });

  it("sends exactly one optimize request per Optimize click", async () => {
    const fetchMock = mockOptimizeFetch(OPTIMIZE_OK);
    vi.stubGlobal("fetch", fetchMock);
    renderWithClient(<PortfolioPage />);
    fireEvent.click(screen.getByRole("button", { name: /optimize/i }));
    await waitFor(() => {
      expect(screen.getByTestId("allocation-table")).toBeTruthy();
    });
    const optimizeCalls = fetchMock.mock.calls.filter(([input]) =>
      String(input).includes("/portfolio/optimize"),
    );
    expect(optimizeCalls).toHaveLength(1);
  });

  it("renders the allocation table with weights, sectors, and risk contributions", async () => {
    renderWithClient(<PortfolioPage />);
    fireEvent.click(screen.getByRole("button", { name: /optimize/i }));
    await waitFor(() => {
      expect(screen.getByTestId("allocation-table")).toBeTruthy();
    });
    const table = screen.getByTestId("allocation-table");
    expect(table.textContent).toContain("T01");
    expect(table.textContent).toContain("40.0%");
    expect(table.textContent).toContain("Technology");
    // Risk contribution rendered as a percentage with a label (never color-only).
    expect(table.textContent).toContain("55.0%");
  });

  it("renders the rule-based explanation and binding constraints", async () => {
    renderWithClient(<PortfolioPage />);
    fireEvent.click(screen.getByRole("button", { name: /optimize/i }));
    await waitFor(() => {
      expect(screen.getByText(/optimizer selected 3 names/i)).toBeTruthy();
    });
    expect(screen.getByText(/max_weight: T01 at 40%/i)).toBeTruthy();
    // The not-advice caveat is always visible (may appear in several panels).
    expect(
      screen.getAllByText(/model estimates, not advice/i).length,
    ).toBeGreaterThan(0);
  });

  it("renders the frontier with min_vol / max_sharpe / user markers", async () => {
    renderWithClient(<PortfolioPage />);
    fireEvent.click(screen.getByRole("button", { name: /optimize/i }));
    await waitFor(() => {
      expect(screen.getByTestId("frontier-chart")).toBeTruthy();
    });
    // All three reference kinds are labeled (not color-only).
    const chart = screen.getByTestId("frontier-chart");
    expect(chart.textContent).toContain("Min vol");
    expect(chart.textContent).toContain("Max Sharpe");
    expect(chart.textContent).toContain("Your portfolio");
  });

  it("draws only the three reference markers, never an interpolated frontier line", async () => {
    renderWithClient(<PortfolioPage />);
    fireEvent.click(screen.getByRole("button", { name: /optimize/i }));
    await waitFor(() => {
      expect(screen.getByTestId("frontier-chart")).toBeTruthy();
    });
    const chart = screen.getByTestId("frontier-chart");
    await waitFor(() => {
      expect(chart.querySelectorAll(".recharts-scatter").length).toBe(3);
    });
    expect(chart.querySelectorAll(".recharts-line").length).toBe(0);
  });

  it("renders the correlation heatmap with tickers and coefficients", async () => {
    renderWithClient(<PortfolioPage />);
    fireEvent.click(screen.getByRole("button", { name: /optimize/i }));
    await waitFor(() => {
      expect(screen.getByTestId("correlation-heatmap")).toBeTruthy();
    });
    const heatmap = screen.getByTestId("correlation-heatmap");
    expect(heatmap.textContent).toContain("T01");
    expect(heatmap.textContent).toContain("0.30");
  });

  it("shows the blocked state with the shortfall when the pool is too small", async () => {
    vi.stubGlobal(
      "fetch",
      mockOptimizeFetch(
        {
          type: "https://finanalyzer2.dev/errors/invalid-input",
          title: "Invalid request",
          detail:
            "candidate pool has 8 scored companies but 20 were requested — lower n_assets or widen the universe",
          status: 422,
        },
        422,
      ),
    );
    renderWithClient(<PortfolioPage />);
    fireEvent.click(screen.getByRole("button", { name: /optimize/i }));
    await waitFor(() => {
      expect(screen.getByText(/8 scored companies but 20/i)).toBeTruthy();
    });
  });

  it("exports the allocation as CSV", async () => {
    const clickSpy = vi.fn();
    // jsdom lacks URL.createObjectURL and anchor navigation.
    Object.defineProperty(URL, "createObjectURL", {
      value: vi.fn(() => "blob:x"),
      configurable: true,
      writable: true,
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      value: vi.fn(),
      configurable: true,
      writable: true,
    });
    const originalCreate = document.createElement.bind(document);
    vi.spyOn(document, "createElement").mockImplementation(((tag: string) => {
      if (tag === "a") {
        const anchor = originalCreate("a");
        anchor.click = clickSpy;
        return anchor;
      }
      return originalCreate(tag);
    }) as unknown as typeof document.createElement);

    renderWithClient(<PortfolioPage />);
    fireEvent.click(screen.getByRole("button", { name: /optimize/i }));
    await waitFor(() => {
      expect(screen.getByTestId("allocation-table")).toBeTruthy();
    });
    fireEvent.click(screen.getByRole("button", { name: /export csv/i }));
    expect(clickSpy).toHaveBeenCalled();

    vi.restoreAllMocks();
  });
});
