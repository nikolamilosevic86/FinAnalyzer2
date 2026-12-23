/**
 * P5.5 component tests: ModelVotes disagreement flag, RankChangeArrow,
 * and the company-page header wiring (confidence badge + rank arrow).
 */
import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ModelVotes } from "./ModelVotes";
import {
  DISAGREEMENT_THRESHOLD,
  hasDisagreement,
  labelForProbability,
} from "./modelVoteDisplay";
import { RankChangeArrow } from "./RankChangeArrow";
import { CompanyPage } from "../../pages/CompanyPage";
import type {
  AnalysisResponse,
  ScoreBreakdownResponse,
  ModelVote,
} from "../../api/company";

const AGREEING: ModelVote[] = [
  {
    model_name: "random_forest",
    model_version: "rf-v1",
    probability: 0.7,
    label: "BUY",
  },
  {
    model_name: "lightgbm",
    model_version: "lgbm-v1",
    probability: 0.75,
    label: "BUY",
  },
];

const DISAGREEING: ModelVote[] = [
  {
    model_name: "random_forest",
    model_version: "rf-v1",
    probability: 0.2,
    label: "AVOID",
  },
  {
    model_name: "lightgbm",
    model_version: "lgbm-v1",
    probability: 0.8,
    label: "BUY",
  },
];

const BREAKDOWN: ScoreBreakdownResponse = {
  ticker: "AAPL",
  run_id: "score-abc",
  composite: {
    score: 72.5,
    grade: "B",
    rank: 3,
    rank_change: -2,
    run_id: "score-abc",
    computed_at: "2026-12-22T01:00:00Z",
  },
  pillars: [
    {
      pillar: "graham",
      normalized: 65,
      weight: 0.16,
      inputs: null,
      reason: null,
    },
    {
      pillar: "ml",
      normalized: null,
      weight: null,
      inputs: null,
      reason: "no predictions",
    },
  ],
};

const ANALYSIS: AnalysisResponse = {
  ticker: "AAPL",
  short_term: {
    upcoming_earnings: [],
    sentiment_snapshot: {
      recency_weighted: 0,
      momentum: null,
      risk_flag: false,
      low_coverage: true,
      pillar_score: 50,
      coverage_count: 0,
    },
  },
  long_term: {
    model_votes: DISAGREEING,
    composite: BREAKDOWN.composite,
    pillar_scores: { graham: 65 },
  },
};

function renderWithClient(ui: ReactElement): void {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  vi.unstubAllGlobals();
});

describe("hasDisagreement", () => {
  it("uses the documented 0.2 threshold", () => {
    expect(DISAGREEMENT_THRESHOLD).toBe(0.2);
  });

  it("flags |ΔP| > 0.2 and passes aligned models", () => {
    expect(hasDisagreement(DISAGREEING)).toBe(true);
    expect(hasDisagreement(AGREEING)).toBe(false);
  });

  it("needs at least two defined probabilities", () => {
    expect(hasDisagreement([AGREEING[0] as ModelVote])).toBe(false);
    expect(hasDisagreement([])).toBe(false);
  });
});

describe("labelForProbability", () => {
  it("maps the §6.1 bands", () => {
    expect(labelForProbability(0.9)).toBe("BUY");
    expect(labelForProbability(0.6)).toBe("BUY");
    expect(labelForProbability(0.5)).toBe("HOLD");
    expect(labelForProbability(0.39)).toBe("AVOID");
  });
});

describe("ModelVotes", () => {
  it("shows the disagreement flag when models diverge", () => {
    render(<ModelVotes votes={DISAGREEING} />);
    expect(screen.getByTestId("model-disagreement")).toBeTruthy();
    expect(screen.getByText(/0\.20/)).toBeTruthy();
    expect(screen.getByText(/0\.80/)).toBeTruthy();
  });

  it("shows no flag when models align", () => {
    render(<ModelVotes votes={AGREEING} />);
    expect(screen.queryByTestId("model-disagreement")).toBeNull();
  });

  it("renders model versions for provenance", () => {
    render(<ModelVotes votes={AGREEING} />);
    expect(screen.getByText(/version rf-v1/)).toBeTruthy();
    expect(screen.getByText(/version lgbm-v1/)).toBeTruthy();
  });
});

describe("RankChangeArrow", () => {
  it("renders ▲/▼ with the number", () => {
    render(<RankChangeArrow rankChange={2} />);
    expect(screen.getByLabelText("rank up 2")).toBeTruthy();
  });

  it("renders ▼ with the absolute number", () => {
    render(<RankChangeArrow rankChange={-3} />);
    expect(screen.getByLabelText("rank down 3")).toBeTruthy();
  });

  it("renders — for null, undefined, and zero", () => {
    const { unmount } = render(<RankChangeArrow rankChange={null} />);
    expect(screen.getByText("—")).toBeTruthy();
    unmount();
    const { unmount: unmount2 } = render(<RankChangeArrow rankChange={0} />);
    expect(screen.getByText("—")).toBeTruthy();
    unmount2();
    render(<RankChangeArrow rankChange={undefined} />);
    expect(screen.getByText("—")).toBeTruthy();
  });
});

describe("CompanyPage header wiring", () => {
  function mockCompanyFetch(): void {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/score-breakdown")) {
          return Promise.resolve(
            new Response(JSON.stringify(BREAKDOWN), { status: 200 }),
          );
        }
        if (url.includes("/analysis")) {
          return Promise.resolve(
            new Response(JSON.stringify(ANALYSIS), { status: 200 }),
          );
        }
        if (url.includes("/sentiment-series") || url.includes("/news")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                ticker: "AAPL",
                points: [],
                total: 0,
                items: [],
              }),
              {
                status: 200,
              },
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
        if (url.endsWith("/company/AAPL")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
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
                  close: 102,
                  as_of: "2026-12-22",
                  week_52_high: 150,
                  week_52_low: 90,
                  reason: null,
                },
                fundamentals_as_of: null,
                fundamentals: [],
              }),
              { status: 200 },
            ),
          );
        }
        // Remaining detail endpoints: empty-but-valid payloads.
        return Promise.resolve(
          new Response(
            JSON.stringify({ reason: "no data", executives: [], peers: [] }),
            {
              status: 200,
            },
          ),
        );
      }),
    );
  }

  it("shows the confidence badge and rank-change arrow in the header", async () => {
    mockCompanyFetch();
    renderWithClient(<CompanyPage ticker="AAPL" />);
    await waitFor(() => {
      expect(screen.getByTestId("company-header-score")).toBeTruthy();
    });
    const header = screen.getByTestId("company-header-score");
    expect(header.textContent).toContain("72.5");
    expect(header.textContent).toContain("1/6"); // only graham has data
    expect(header.textContent).toContain("rank #3");
    expect(screen.getByLabelText("rank down 2")).toBeTruthy();
  });

  it("renders the financial statements section, tolerating a malformed payload", async () => {
    mockCompanyFetch();
    renderWithClient(<CompanyPage ticker="AAPL" />);
    expect(
      await screen.findByRole("region", { name: "Financial statements" }),
    ).toBeInTheDocument();
    // The catch-all mock omits `periods` → empty state with the reason.
    expect(await screen.findByText(/N\/A — no data/)).toBeInTheDocument();
  });

  it("shows the 52-week range position as a one-decimal percentage", async () => {
    mockCompanyFetch();
    renderWithClient(<CompanyPage ticker="AAPL" />);
    // close 102 within 90–150 → 20.0% of the range.
    await waitFor(() => {
      expect(screen.getByText("20.0%")).toBeTruthy();
    });
  });
});
