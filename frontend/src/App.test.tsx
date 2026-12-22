/**
 * App shell tests (P2.12): navbar renders, dashboard loads through the
 * ranking hook, error boundary keeps the navbar alive.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";

const RANKING_RESPONSE = {
  run_id: "score-abc123",
  computed_at: "2026-12-22T01:00:00Z",
  total: 2,
  page: 1,
  page_size: 50,
  rows: [
    {
      ticker: "AAPL",
      name: "Apple",
      sector: "Technology",
      currency: "USD",
      score: 88.4,
      grade: "A",
      rank: 1,
      rankChange: 2,
      pillars: { value: 70, quality: 95, graham: 88, ml: 92, sentiment: 60, analysts: 75 },
      riskBand: "Moderate",
      annualizedVol: 0.28,
      dividendYield: 0.004,
    },
    {
      ticker: "NVDA",
      name: "NVIDIA",
      sector: "Technology",
      currency: "USD",
      score: 61.2,
      grade: "C",
      rank: 2,
      rankChange: -1,
      pillars: { value: 40, quality: 80, graham: 30 },
      riskBand: "High",
      annualizedVol: 0.48,
      dividendYield: null,
    },
  ],
};

afterEach(() => {
  vi.restoreAllMocks();
});

describe("App shell", () => {
  it("renders the navbar with the four primary views", () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(RANKING_RESPONSE), { status: 200 }),
    );
    render(<App />);
    expect(screen.getByRole("navigation", { name: "Primary" })).toBeInTheDocument();
    for (const item of ["Dashboard", "Portfolio", "Compare", "Watchlist"]) {
      expect(screen.getByRole("button", { name: item })).toBeInTheDocument();
    }
  });

  it("loads and renders the ranked dashboard rows", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(RANKING_RESPONSE), { status: 200 }),
    );
    render(<App />);
    expect(
      await screen.findByText("AAPL", {}, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(screen.getByText("NVDA")).toBeInTheDocument();
    expect(screen.getByText("88.4")).toBeInTheDocument();
  });

  it("shows the error card when the ranking fails, navbar intact", async () => {
    // A Response body can only be consumed once — return a fresh Response
    // per call (mockResolvedValue would hand the same consumed body to the
    // retry attempt, losing the correlation ID).
    vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
      new Response(
        JSON.stringify({
          type: "https://finanalyzer2.dev/errors/internal-error",
          title: "Something went wrong",
          detail: "An unexpected error occurred.",
          status: 500,
          correlation_id: "01JGQ9ABCDEF",
        }),
        { status: 500, headers: { "content-type": "application/problem+json" } },
      ),
    );
    render(<App />);
    expect(
      await screen.findByText(/couldn't load the ranking/i, {}, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(screen.getByText(/01JGQ9ABCDEF/)).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Primary" })).toBeInTheDocument();
  });

  it("switches to the Portfolio Builder page", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(RANKING_RESPONSE), { status: 200 }),
    );
    render(<App />);
    await userEvent.click(screen.getByRole("button", { name: "Portfolio" }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /optimize/i })).toBeInTheDocument();
    });
  });
});
