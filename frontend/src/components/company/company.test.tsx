/**
 * Company page component tests (P5.4, design §4.3).
 *
 * PriceChart SMA overlays + sentiment toggle; FundamentalsGrid
 * ▲/▼/● vs sector median with N/A-with-reason; IntrinsicValuePanel V /
 * MoS band / inputs / limitations; ScoreBreakdown pillar expansion;
 * AnalystPanel distribution; ExecutivesPanel insider summary;
 * PeerPanel chips + table; AnalysisTabs switching.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { PriceChart } from "./PriceChart";
import { FundamentalsGrid } from "./FundamentalsGrid";
import { IntrinsicValuePanel } from "./IntrinsicValuePanel";
import { ScoreBreakdown } from "./ScoreBreakdown";
import { AnalystPanel } from "./AnalystPanel";
import { ExecutivesPanel } from "./ExecutivesPanel";
import { PeerPanel } from "./PeerPanel";
import { AnalysisTabs } from "./AnalysisTabs";
import { smaSeries } from "../../lib/sma";
import {
  formatCurrency,
  formatDeltaPercent,
  formatPercent,
} from "../../lib/format";
import type {
  AnalystsResponse,
  AnalysisResponse,
  ExecutivesResponse,
  MetricComparison,
  PeersResponse,
  PricesResponse,
  ScoreBreakdownResponse,
} from "../../api/company";

// ---------------------------------------------------------------------------
// Fixtures
// ---------------------------------------------------------------------------

const PRICES: PricesResponse = {
  ticker: "AAPL",
  bars: Array.from({ length: 60 }, (_, i) => {
    // Unique ascending dates (2026-10-01 … 2026-11-29).
    const day = new Date(Date.UTC(2026, 9, 1) + i * 86_400_000);
    return {
      date: day.toISOString().slice(0, 10),
      open: 100 + i,
      high: 105 + i,
      low: 99 + i,
      close: 102 + i,
      adj_close: 102 + i,
      volume: 1_000_000,
    };
  }),
};

const METRICS: MetricComparison[] = [
  {
    metric: "pe_ratio",
    value: 20.0,
    sector_median: 10.0,
    delta: 10.0,
    delta_pct: 1.0,
    reason: null,
  },
  {
    metric: "ps_ratio",
    value: null,
    sector_median: 9.0,
    delta: null,
    delta_pct: null,
    reason: "not provided by the data source",
  },
];

const BREAKDOWN: ScoreBreakdownResponse = {
  ticker: "AAPL",
  run_id: "score-abc",
  composite: {
    score: 72.5,
    grade: "B",
    rank: 1,
    rank_change: null,
    run_id: "score-abc",
    computed_at: "2026-12-22T01:00:00Z",
  },
  pillars: [
    {
      pillar: "graham",
      normalized: 65.0,
      weight: 0.16,
      inputs: { eps: 6.0, intrinsic_v: 150.0, margin_of_safety: 0.32 },
      reason: null,
    },
    {
      pillar: "ml",
      normalized: null,
      weight: null,
      inputs: null,
      reason: "no ML model predictions available",
    },
  ],
};

const ANALYSTS: AnalystsResponse = {
  consensus: "buy",
  mean_target: 120,
  low_target: 90,
  high_target: 150,
  analyst_count: 12,
  distribution: { strong_buy: 5, buy: 4, hold: 2, sell: 1, strong_sell: 0 },
  as_of: "2026-12-22",
  reason: null,
};

const EXECUTIVES: ExecutivesResponse = {
  executives: [{ name: "Tim Cook", title: "CEO", age: 64, since: 2011 }],
  insider_summary: { net_shares_6m: 1000, buys_6m: 1, sells_6m: 1 },
  reason: null,
};

const PEERS: PeersResponse = {
  ticker: "AAPL",
  sector: "Technology",
  peers: [
    { ticker: "MSFT", name: "Microsoft", score: 70.2, grade: "B", rank: 2 },
    { ticker: "GOOG", name: "Alphabet", score: 55.0, grade: "C", rank: 3 },
  ],
};

const ANALYSIS: AnalysisResponse = {
  ticker: "AAPL",
  short_term: {
    upcoming_earnings: [
      {
        earnings_date: "2027-01-28",
        eps_estimate: 2.35,
        revenue_estimate: null,
        hour: "amc",
      },
    ],
    sentiment_snapshot: {
      recency_weighted: 0.2,
      momentum: 0.1,
      risk_flag: false,
      low_coverage: false,
      pillar_score: 55.0,
      coverage_count: 3,
    },
  },
  long_term: {
    model_votes: [
      {
        model_name: "random_forest",
        model_version: "random_forest-abc",
        probability: 0.81,
        label: "BUY",
      },
    ],
    composite: {
      score: 72.5,
      grade: "B",
      rank: 1,
      rank_change: null,
      run_id: "score-abc",
      computed_at: "2026-12-22T01:00:00Z",
    },
    pillar_scores: { graham: 65.0 },
  },
};

function renderWithClient(ui: ReactElement): void {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

function mockCompanyFetch(): void {
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/prices")) {
        return Promise.resolve(
          new Response(JSON.stringify(PRICES), { status: 200 }),
        );
      }
      if (url.includes("/sentiment-series")) {
        return Promise.resolve(
          new Response(JSON.stringify({ ticker: "AAPL", points: [] }), {
            status: 200,
          }),
        );
      }
      if (url.includes("/intrinsic-value")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              intrinsic_v: 150.0,
              price: 102.0,
              margin_of_safety: 0.32,
              inputs: { eps: 6.0, growth_g: 10.0, bond_yield_y: 4.4 },
              as_of: "2026-12-22",
              reason: null,
            }),
            { status: 200 },
          ),
        );
      }
      if (url.includes("/score-breakdown")) {
        return Promise.resolve(
          new Response(JSON.stringify(BREAKDOWN), { status: 200 }),
        );
      }
      if (url.includes("/analysts")) {
        return Promise.resolve(
          new Response(JSON.stringify(ANALYSTS), { status: 200 }),
        );
      }
      if (url.includes("/executives")) {
        return Promise.resolve(
          new Response(JSON.stringify(EXECUTIVES), { status: 200 }),
        );
      }
      if (url.includes("/peers")) {
        return Promise.resolve(
          new Response(JSON.stringify(PEERS), { status: 200 }),
        );
      }
      if (url.includes("/analysis")) {
        return Promise.resolve(
          new Response(JSON.stringify(ANALYSIS), { status: 200 }),
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    }),
  );
}

beforeEach(() => {
  vi.unstubAllGlobals();
});

// ---------------------------------------------------------------------------
// Pure helpers
// ---------------------------------------------------------------------------

describe("smaSeries", () => {
  it("returns null until the window fills, then the rolling average", () => {
    const result = smaSeries([1, 2, 3, 4], 2);
    expect(result[0]).toBeNull();
    expect(result[1]).toBe(1.5);
    expect(result[2]).toBe(2.5);
    expect(result[3]).toBe(3.5);
  });

  it("returns the full average once the window covers the series", () => {
    const result = smaSeries([10, 20, 30], 3);
    expect(result[2]).toBe(20);
  });
});

describe("format helpers", () => {
  it("formats currency in the reporting currency", () => {
    expect(formatCurrency(102.5, "USD")).toBe("$102.50");
    expect(formatCurrency(102.5, "EUR")).toContain("102.50");
  });

  it("formats percentages with one decimal and signed deltas", () => {
    expect(formatPercent(0.32)).toBe("32.0%");
    expect(formatDeltaPercent(1.0)).toBe("+100.0%");
    expect(formatDeltaPercent(-0.12)).toBe("-12.0%");
  });
});

// ---------------------------------------------------------------------------
// PriceChart
// ---------------------------------------------------------------------------

describe("PriceChart", () => {
  it("renders the chart with SMA overlays in the ARIA label and a sr-only table", async () => {
    mockCompanyFetch();
    renderWithClient(<PriceChart ticker="AAPL" currency="USD" />);
    await waitFor(() => {
      expect(screen.getByRole("img", { name: /adjusted close/i })).toBeTruthy();
    });
    expect(
      screen.getByRole("img", { name: /50- and 200-day moving averages/i }),
    ).toBeTruthy();
    expect(screen.getByText("2026-10-01", { selector: "td" })).toBeTruthy();
  });

  it("shows the price change over the range as a signed one-decimal percentage", async () => {
    mockCompanyFetch();
    renderWithClient(<PriceChart ticker="AAPL" currency="USD" />);
    await waitFor(() => {
      expect(screen.getByRole("img", { name: /adjusted close/i })).toBeTruthy();
    });
    // 102 → 161 over the 1Y window: +57.84…% → "+57.8%".
    expect(screen.getByText(/^\+57\.8%/)).toBeTruthy();
  });

  it("toggles the sentiment overlay on and off", async () => {
    mockCompanyFetch();
    renderWithClient(<PriceChart ticker="AAPL" currency="USD" />);
    await waitFor(() => {
      expect(screen.getByRole("img", { name: /adjusted close/i })).toBeTruthy();
    });
    const toggle = screen.getByRole("checkbox", { name: /sentiment overlay/i });
    expect(
      screen.getByRole("img", {
        name: /with 50- and 200-day moving averages$/i,
      }),
    ).toBeTruthy();
    fireEvent.click(toggle);
    expect(
      screen.getByRole("img", { name: /and daily sentiment overlay/i }),
    ).toBeTruthy();
  });
});

// ---------------------------------------------------------------------------
// FundamentalsGrid
// ---------------------------------------------------------------------------

describe("FundamentalsGrid", () => {
  it("shows value, sector median, and the ▲/▼ marker with delta", () => {
    render(
      <FundamentalsGrid metrics={METRICS} currency="USD" asOf="2026-12-22" />,
    );
    expect(screen.getByTestId("metric-pe_ratio").textContent).toContain("P/E");
    expect(screen.getByText("+100.0%")).toBeTruthy();
    // The ▲ marker sits in the same cell as the delta (aria-hidden glyph).
    const deltaCell = screen.getByText("+100.0%").closest("td");
    expect(deltaCell?.textContent).toContain("▲");
  });

  it("labels trailing EPS and formats it in the reporting currency", () => {
    render(
      <FundamentalsGrid
        metrics={[
          {
            metric: "eps_ttm",
            value: 8.98,
            sector_median: 4.5,
            delta: 4.48,
            delta_pct: 0.9956,
            reason: null,
          },
        ]}
        currency="EUR"
        asOf="2026-12-22"
      />,
    );
    expect(screen.getByTestId("metric-eps_ttm").textContent).toBe("EPS (TTM)");
    expect(screen.getByText("€8.98")).toBeInTheDocument();
    expect(screen.getByText("€4.50")).toBeInTheDocument();
  });

  it("renders N/A with reason for missing metrics", () => {
    render(<FundamentalsGrid metrics={METRICS} currency="USD" asOf={null} />);
    const row = screen.getByTestId("metric-ps_ratio");
    expect(row).toBeTruthy();
    const naCells = screen.getAllByText("N/A");
    expect(naCells.length).toBeGreaterThan(0);
  });
});

// ---------------------------------------------------------------------------
// IntrinsicValuePanel
// ---------------------------------------------------------------------------

describe("IntrinsicValuePanel", () => {
  it("shows V, price, MoS band, and the raw inputs", async () => {
    mockCompanyFetch();
    renderWithClient(<IntrinsicValuePanel ticker="AAPL" currency="USD" />);
    await waitFor(() => {
      expect(screen.getByText(/V =/)).toBeTruthy();
    });
    expect(screen.getByText(/\$150\.00/)).toBeTruthy();
    expect(screen.getByText(/price \$102\.00/)).toBeTruthy();
    expect(screen.getByText(/32\.0%/)).toBeTruthy();
    expect(screen.getByText(/eps/i)).toBeTruthy();
    expect(screen.getByText(/limitations/i)).toBeTruthy();
  });

  it("shows the reason when no estimate exists", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve(
          new Response(
            JSON.stringify({
              intrinsic_v: null,
              price: null,
              margin_of_safety: null,
              inputs: null,
              as_of: null,
              reason: "no intrinsic-value computation available yet",
            }),
            { status: 200 },
          ),
        ),
      ),
    );
    renderWithClient(<IntrinsicValuePanel ticker="JPM" currency="USD" />);
    await waitFor(() => {
      expect(screen.getByText(/no intrinsic-value computation/i)).toBeTruthy();
    });
  });
});

// ---------------------------------------------------------------------------
// ScoreBreakdown
// ---------------------------------------------------------------------------

describe("ScoreBreakdown", () => {
  it("lists pillars with score and weight, and expands raw inputs", async () => {
    mockCompanyFetch();
    renderWithClient(<ScoreBreakdown ticker="AAPL" />);
    await waitFor(() => {
      expect(screen.getByText(/composite/i)).toBeTruthy();
    });
    expect(screen.getByText("Graham")).toBeTruthy();
    expect(screen.getByText(/weight 16%/)).toBeTruthy();
    fireEvent.click(
      screen.getByRole("button", { name: /expand graham inputs/i }),
    );
    expect(screen.getByTestId("pillar-inputs-graham").textContent).toContain(
      "150",
    );
  });

  it("shows N/A with reason for missing pillars", async () => {
    mockCompanyFetch();
    renderWithClient(<ScoreBreakdown ticker="AAPL" />);
    await waitFor(() => {
      expect(
        screen.getByText(/no ML model predictions available/i),
      ).toBeTruthy();
    });
  });
});

// ---------------------------------------------------------------------------
// AnalystPanel
// ---------------------------------------------------------------------------

describe("AnalystPanel", () => {
  it("renders the distribution with exact counts and the mean target", async () => {
    mockCompanyFetch();
    renderWithClient(<AnalystPanel ticker="AAPL" currency="USD" />);
    await waitFor(() => {
      expect(screen.getByText(/mean target \$120\.00/)).toBeTruthy();
    });
    expect(
      screen.getByText("Strong buy:").closest("li")?.textContent,
    ).toContain("5");
    expect(screen.getByText(/12 analysts/)).toBeTruthy();
  });

  it("shows the distribution even when the provider gave no consensus label", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve(
          new Response(JSON.stringify({ ...ANALYSTS, consensus: null }), {
            status: 200,
          }),
        ),
      ),
    );
    renderWithClient(<AnalystPanel ticker="AAPL" currency="USD" />);
    await waitFor(() => {
      expect(screen.getByText(/mean target \$120\.00/)).toBeTruthy();
    });
  });

  it("flags low coverage under 5 analysts", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve(
          new Response(JSON.stringify({ ...ANALYSTS, analyst_count: 3 }), {
            status: 200,
          }),
        ),
      ),
    );
    renderWithClient(<AnalystPanel ticker="AAPL" currency="USD" />);
    await waitFor(() => {
      expect(screen.getByText(/low coverage/i)).toBeTruthy();
    });
  });
});

// ---------------------------------------------------------------------------
// ExecutivesPanel
// ---------------------------------------------------------------------------

describe("ExecutivesPanel", () => {
  it("renders officers and the six-month insider net", async () => {
    mockCompanyFetch();
    renderWithClient(<ExecutivesPanel ticker="AAPL" />);
    await waitFor(() => {
      expect(screen.getByText(/Tim Cook/)).toBeTruthy();
    });
    expect(screen.getByText(/1 buys · 1 sells/)).toBeTruthy();
    expect(screen.getByText(/\+1,000/)).toBeTruthy();
    expect(screen.getByText(/context, not a signal/i)).toBeTruthy();
  });
});

// ---------------------------------------------------------------------------
// PeerPanel
// ---------------------------------------------------------------------------

describe("PeerPanel", () => {
  it("renders peer chips and the mini-table with scores", async () => {
    mockCompanyFetch();
    renderWithClient(<PeerPanel ticker="AAPL" onCompare={() => undefined} />);
    await waitFor(() => {
      expect(screen.getAllByText("MSFT").length).toBeGreaterThan(0);
    });
    expect(screen.getByText("70.2")).toBeTruthy();
    expect(
      screen.getByRole("button", { name: /send msft to compare/i }),
    ).toBeTruthy();
  });

  it("sends the company and the peer to Compare", async () => {
    mockCompanyFetch();
    const onCompare = vi.fn();
    renderWithClient(<PeerPanel ticker="AAPL" onCompare={onCompare} />);
    const button = await screen.findByRole("button", {
      name: /send msft to compare/i,
    });
    fireEvent.click(button);
    expect(onCompare).toHaveBeenCalledWith(["AAPL", "MSFT"]);
  });

  it("hides the Compare buttons when there is nowhere to send them", async () => {
    mockCompanyFetch();
    renderWithClient(<PeerPanel ticker="AAPL" />);
    await waitFor(() => {
      expect(screen.getAllByText("MSFT").length).toBeGreaterThan(0);
    });
    expect(
      screen.queryByRole("button", { name: /send msft to compare/i }),
    ).toBeNull();
  });
});

// ---------------------------------------------------------------------------
// AnalysisTabs
// ---------------------------------------------------------------------------

describe("AnalysisTabs", () => {
  it("switches between short-term and long-term tabs", async () => {
    mockCompanyFetch();
    renderWithClient(<AnalysisTabs ticker="AAPL" />);
    await waitFor(() => {
      expect(screen.getByText(/2027-01-28/)).toBeTruthy();
    });
    fireEvent.click(screen.getByRole("tab", { name: /long-term/i }));
    await waitFor(() => {
      expect(screen.getAllByText(/random_forest/).length).toBeGreaterThan(0);
    });
    expect(screen.getByText(/0\.81/)).toBeTruthy();
    expect(screen.getByText(/not predictions or advice/i)).toBeTruthy();
  });

  it("shows N/A instead of a neutral 0 when no news was scored", async () => {
    const empty = {
      ...ANALYSIS,
      short_term: {
        ...ANALYSIS.short_term,
        sentiment_snapshot: {
          recency_weighted: 0,
          momentum: null,
          risk_flag: false,
          low_coverage: true,
          pillar_score: 50,
          coverage_count: 0,
        },
      },
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve(new Response(JSON.stringify(empty), { status: 200 })),
      ),
    );
    renderWithClient(<AnalysisTabs ticker="AAPL" />);
    await waitFor(() => {
      expect(screen.getByText(/no scored news/i)).toBeTruthy();
    });
    expect(screen.queryByText(/recency-weighted/)).toBeNull();
  });
});
