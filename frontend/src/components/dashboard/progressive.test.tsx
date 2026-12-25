/**
 * Progressive-fill tests: rows that have a price but no score yet render
 * with an explicit "Not scored yet" reason, sort after scored rows, and the
 * dashboard shows them (with a note) instead of the "no scoring run" empty
 * state.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DashboardPage } from "../../pages/DashboardPage";
import { HELP } from "../../content/help";
import type { RankingResponse, RankingRow } from "../../api/types";
import { DashboardInsights } from "./DashboardInsights";
import { RankingTable } from "./RankingTable";
import { ScoreBadge } from "./ScoreBadge";
import { exportRankingCsv } from "./csv";

const SCORED: RankingRow = {
  ticker: "AAPL",
  name: "Apple",
  sector: "Technology",
  currency: "USD",
  score: 72.5,
  grade: "B",
  rank: 1,
  pillars: { value: 80 },
  price: 200.5,
  change1d: 0.0123,
  priceDate: "2026-12-24",
  scored: true,
};

const FALLING: RankingRow = {
  ...SCORED,
  ticker: "MSFT",
  name: "Microsoft",
  score: 60,
  grade: "C",
  rank: 2,
  price: 410,
  change1d: -0.025,
};

const UNSCORED: RankingRow = {
  ticker: "ADS.DE",
  name: "Adidas",
  sector: null,
  currency: "EUR",
  score: null,
  grade: null,
  rank: null,
  pillars: {},
  price: 1234.5,
  change1d: null,
  priceDate: "2026-12-23",
  scored: false,
};

const tickerOrder = (): (string | null)[] =>
  screen.getAllByTestId("ranking-ticker").map((el) => el.textContent);

describe("ScoreBadge for unscored rows", () => {
  it("shows N/A with the reason as text", () => {
    render(<ScoreBadge score={null} grade={null} />);
    expect(screen.getByText("N/A")).toBeInTheDocument();
    expect(screen.getByText("Not scored yet")).toBeInTheDocument();
  });
});

describe("RankingTable with prices and unscored rows", () => {
  it("formats the price in the row's reporting currency", () => {
    render(<RankingTable rows={[SCORED, UNSCORED]} />);
    expect(screen.getByText("$200.50")).toBeInTheDocument();
    expect(screen.getByText("€1,234.50")).toBeInTheDocument();
  });

  it("shows the 1D change with an arrow and a signed one-decimal percent", () => {
    render(<RankingTable rows={[SCORED, FALLING]} />);
    expect(screen.getByText("▲ +1.2%")).toBeInTheDocument();
    expect(screen.getByText("▼ -2.5%")).toBeInTheDocument();
  });

  it("exposes the price date on the price and 1D cells", () => {
    render(<RankingTable rows={[SCORED]} />);
    expect(screen.getByText("$200.50")).toHaveAttribute(
      "title",
      expect.stringContaining("Dec 24, 2026"),
    );
    expect(screen.getByText("▲ +1.2%").closest("[title]")).toHaveAttribute(
      "title",
      expect.stringContaining("Dec 24, 2026"),
    );
  });

  it("writes N/A for a missing price and 1D change, never 0", () => {
    const noPrice: RankingRow = {
      ...UNSCORED,
      price: null,
      change1d: null,
      priceDate: null,
    };
    render(<RankingTable rows={[noPrice]} />);
    const row = screen.getByText("ADS.DE").closest("tr") as HTMLElement;
    expect(within(row).getAllByText("N/A").length).toBeGreaterThanOrEqual(2);
    expect(within(row).queryByText(/0\.0%/)).toBeNull();
  });

  it("renders an unscored row with a text reason instead of a score", () => {
    render(<RankingTable rows={[UNSCORED]} />);
    const row = screen.getByText("ADS.DE").closest("tr") as HTMLElement;
    expect(within(row).getByText("Not scored yet")).toBeInTheDocument();
    expect(within(row).queryByText(/NaN|null/)).toBeNull();
  });

  it("keeps unscored rows after scored rows when sorting by score in either direction", async () => {
    render(<RankingTable rows={[UNSCORED, FALLING, SCORED]} />);
    expect(tickerOrder()).toEqual(["AAPL", "MSFT", "ADS.DE"]);
    await userEvent.click(screen.getByRole("button", { name: /^score$/i }));
    expect(tickerOrder()).toEqual(["MSFT", "AAPL", "ADS.DE"]);
  });

  it("expands an unscored row without breaking", async () => {
    render(<RankingTable rows={[UNSCORED]} />);
    await userEvent.click(
      screen.getByRole("button", { name: "expand ADS.DE" }),
    );
    expect(screen.getByTestId("pillar-breakdown-ADS.DE")).toBeInTheDocument();
  });
});

describe("CSV export with prices", () => {
  it("includes price and 1D change and N/A for unscored scores", () => {
    const csv = exportRankingCsv(
      [SCORED, UNSCORED],
      ["ticker", "price", "change1d", "score"],
    );
    expect(csv.trim().split("\n")).toEqual([
      "ticker,price,change1d,score",
      "AAPL,200.5,0.0123,72.5",
      "ADS.DE,1234.5,N/A,N/A",
    ]);
  });
});

describe("DashboardInsights with unscored rows", () => {
  it("computes figures from scored rows only", () => {
    render(<DashboardInsights rows={[SCORED, FALLING, UNSCORED]} total={2} />);
    expect(screen.getAllByText("66.3").length).toBeGreaterThan(0);
    expect(
      screen.getByText(/based on the 2 companies on this page/i),
    ).toBeInTheDocument();
  });

  it("renders nothing when no row is scored yet", () => {
    const { container } = render(
      <DashboardInsights rows={[UNSCORED]} total={0} />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status });
}

function ranking(
  rows: RankingRow[],
  overrides: Partial<RankingResponse> = {},
): RankingResponse {
  return {
    run_id: "run-1",
    computed_at: "2026-12-22T00:00:00Z",
    total: rows.length,
    scored_total: rows.filter((row) => row.score !== null).length,
    page: 1,
    page_size: 50,
    rows,
    ...overrides,
  };
}

function stubRanking(body: () => RankingResponse): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn((input: RequestInfo | URL) =>
    Promise.resolve(
      String(input).includes("/ranking") ? json(body()) : json({}, 404),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderPage(
  ui: React.ReactElement,
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } }),
): QueryClient {
  render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
  return client;
}

describe("DashboardPage progressive fill", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("always requests unscored rows", async () => {
    const fetchMock = stubRanking(() => ranking([SCORED]));
    renderPage(<DashboardPage />);
    await screen.findByText("Apple");
    expect(String(fetchMock.mock.calls[0]?.[0])).toContain(
      "include_unscored=true",
    );
  });

  it("requests unscored rows for the watchlist view too", async () => {
    const fetchMock = stubRanking(() => ranking([SCORED]));
    renderPage(<DashboardPage tickerFilter={["AAPL"]} />);
    await screen.findByText("Apple");
    expect(String(fetchMock.mock.calls[0]?.[0])).toContain(
      "include_unscored=true",
    );
  });

  it("shows scored and total counts in the header chip", async () => {
    stubRanking(() => ranking([SCORED, UNSCORED]));
    renderPage(<DashboardPage />);
    expect(await screen.findByText("1 scored · 2 companies")).toBeVisible();
  });

  it("shows the run id and computed time only when a run exists", async () => {
    stubRanking(() => ranking([SCORED]));
    renderPage(<DashboardPage />);
    expect(await screen.findByText(/run run-1 · computed/)).toBeVisible();
  });

  it("shows unscored rows and an info note instead of the empty state when no run exists yet", async () => {
    stubRanking(() =>
      ranking([UNSCORED], { run_id: "", computed_at: "", scored_total: 0 }),
    );
    renderPage(<DashboardPage />);
    expect(await screen.findByText("Adidas")).toBeVisible();
    expect(screen.getByText(HELP.unscoredNote)).toBeVisible();
    expect(screen.getByText("0 scored · 1 companies")).toBeVisible();
    expect(screen.queryByText(HELP.noScoringRunTitle)).toBeNull();
    expect(screen.queryByText(/· computed/)).toBeNull();
  });

  it("still shows the no-scoring-run empty state when there are no rows at all", async () => {
    stubRanking(() =>
      ranking([], { run_id: "", computed_at: "", scored_total: 0 }),
    );
    renderPage(<DashboardPage />);
    expect(await screen.findByText(HELP.noScoringRunTitle)).toBeVisible();
  });

  it("hides the info note once every company is scored", async () => {
    stubRanking(() => ranking([SCORED]));
    renderPage(<DashboardPage />);
    await screen.findByText("Apple");
    expect(screen.queryByText(HELP.unscoredNote)).toBeNull();
  });

  it("keeps the table on screen while a pipeline-driven refetch is in flight", async () => {
    let calls = 0;
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      if (!String(input).includes("/ranking")) {
        return Promise.resolve(json({}, 404));
      }
      calls += 1;
      return calls === 1
        ? Promise.resolve(json(ranking([UNSCORED])))
        : new Promise<Response>(() => undefined);
    });
    vi.stubGlobal("fetch", fetchMock);
    const client = renderPage(<DashboardPage />);
    await screen.findByText("Adidas");
    await client.invalidateQueries({
      queryKey: ["ranking"],
      refetchType: "none",
    });
    void client.refetchQueries({ queryKey: ["ranking"] });
    await waitFor(() => expect(calls).toBe(2));
    expect(screen.getByText("Adidas")).toBeVisible();
    expect(document.querySelector("[aria-busy='true']")).toBeNull();
  });
});
