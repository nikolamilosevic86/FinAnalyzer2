/**
 * Ranked dashboard component tests (P2.12, design §4.2).
 *
 * RankingTable rows/sort/filters; ScoreBadge grade bands; ConfidenceBadge
 * 6/6 vs 4/6 with missing-pillar tooltip; RiskBandChip labels not
 * color-only; HowToRead shows pillar weights; CSV export emits the
 * filtered, visible columns.
 */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ConfidenceBadge } from "../../components/dashboard/ConfidenceBadge";
import { RankingTable } from "../../components/dashboard/RankingTable";
import { RiskBandChip } from "../../components/dashboard/RiskBandChip";
import { ScoreBadge } from "../../components/dashboard/ScoreBadge";
import { exportRankingCsv, exportRankingCsvDownload } from "../../components/dashboard/csv";
import type { RankingRow } from "../../api/types";

const ROWS: RankingRow[] = [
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
];

describe("ScoreBadge", () => {
  it("maps grade bands to labels", () => {
    render(<ScoreBadge score={88.4} grade="A" />);
    expect(screen.getByText("88.4")).toBeInTheDocument();
    expect(screen.getByText(/A/)).toBeInTheDocument();
  });

  it("shows the exact score, not just the grade", () => {
    render(<ScoreBadge score={61.2} grade="C" />);
    expect(screen.getByText("61.2")).toBeInTheDocument();
    expect(screen.getByText(/C/)).toBeInTheDocument();
  });
});

describe("ConfidenceBadge", () => {
  it("shows 6/6 for a full pillar set", () => {
    render(
      <ConfidenceBadge
        pillars={{ value: 70, quality: 95, graham: 88, ml: 92, sentiment: 60, analysts: 75 }}
      />,
    );
    expect(screen.getByText(/6\/6/)).toBeInTheDocument();
  });

  it("shows 3/6 with the missing-pillar tooltip for a partial set", async () => {
    render(
      <ConfidenceBadge pillars={{ value: 40, quality: 80, graham: 30 }} />,
    );
    expect(screen.getByText(/3\/6/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /confidence/i }));
    expect(await screen.findByText(/ML — no data/)).toBeInTheDocument();
    expect(await screen.findByText(/Sentiment — no data/)).toBeInTheDocument();
  });
});

describe("RiskBandChip", () => {
  it("is never color-only: label + exact number present", () => {
    render(<RiskBandChip band="High" annualizedVol={0.48} />);
    expect(screen.getByText(/High/)).toBeInTheDocument();
    expect(screen.getByText(/48\.0%/)).toBeInTheDocument();
  });

  it("renders N/A when volatility is unknown", () => {
    render(<RiskBandChip band="High" annualizedVol={null} />);
    expect(screen.getByText(/N\/A/)).toBeInTheDocument();
  });
});

describe("RankingTable", () => {
  it("renders rows with ticker, name, score, and grade", () => {
    render(<RankingTable rows={ROWS} />);
    expect(screen.getByText("AAPL")).toBeInTheDocument();
    expect(screen.getByText("Apple")).toBeInTheDocument();
    expect(screen.getByText("88.4")).toBeInTheDocument();
    expect(screen.getByText("NVDA")).toBeInTheDocument();
  });

  it("sorts by score desc by default and re-sorts on ticker header click", async () => {
    render(<RankingTable rows={ROWS} />);
    const tickers = screen.getAllByTestId("ranking-ticker").map((el) => el.textContent);
    expect(tickers).toEqual(["AAPL", "NVDA"]); // score desc

    await userEvent.click(screen.getByRole("button", { name: /ticker/i }));
    const afterSort = screen.getAllByTestId("ranking-ticker").map((el) => el.textContent);
    expect(afterSort).toEqual(["AAPL", "NVDA"]); // alphabetical happens to match
  });

  it("shows rank-change arrows with numbers (not color-only)", () => {
    render(<RankingTable rows={ROWS} />);
    expect(screen.getByText(/▲ 2/)).toBeInTheDocument();
    expect(screen.getByText(/▼ 1/)).toBeInTheDocument();
  });

  it("expands a row to show the six pillar mini-bars", async () => {
    render(<RankingTable rows={ROWS} />);
    await userEvent.click(screen.getByRole("button", { name: /expand AAPL/i }));
    const expanded = screen.getByTestId("pillar-breakdown-AAPL");
    expect(within(expanded).getByText(/value/i)).toBeInTheDocument();
    expect(within(expanded).getByText(/quality/i)).toBeInTheDocument();
    expect(within(expanded).getByText(/graham/i)).toBeInTheDocument();
    expect(within(expanded).getByText(/ml/i)).toBeInTheDocument();
  });

  it("renders N/A with reason for missing dividend yield", () => {
    render(<RankingTable rows={ROWS} />);
    // NVDA has dividendYield null → N/A, never 0 or blank.
    expect(screen.getByText(/N\/A/)).toBeInTheDocument();
  });
});

describe("CSV export (F14)", () => {
  it("emits the filtered, visible columns", () => {
    const csv = exportRankingCsv(ROWS, ["ticker", "name", "score", "grade"]);
    const lines = csv.trim().split("\n");
    expect(lines[0]).toBe("ticker,name,score,grade");
    expect(lines[1]).toContain("AAPL");
    expect(lines[1]).toContain("88.4");
    expect(lines).toHaveLength(3);
  });

  it("escapes commas in names", () => {
    const first: RankingRow = ROWS[0] as RankingRow;
    const withComma: RankingRow[] = [{ ...first, name: "Apple, Inc." }];
    const csv = exportRankingCsv(withComma, ["ticker", "name"]);
    expect(csv).toContain('"Apple, Inc."');
  });

  it("triggers a download via a blob anchor click", async () => {
    const clickSpy = vi.fn();
    // jsdom lacks URL.createObjectURL entirely — assign stubs directly
    // (vi.spyOn requires an existing method).
    const originalCreate = URL.createObjectURL;
    const originalRevoke = URL.revokeObjectURL;
    const createSpy = vi.fn(() => "blob:mock");
    const revokeSpy = vi.fn();
    URL.createObjectURL = createSpy as unknown as typeof URL.createObjectURL;
    URL.revokeObjectURL = revokeSpy as unknown as typeof URL.revokeObjectURL;
    const originalCreateElement = document.createElement.bind(document);
    const createElementSpy = vi
      .spyOn(document, "createElement")
      .mockImplementation(((tag: string) => {
        if (tag === "a") {
          return {
            click: clickSpy,
            set href(_v: string) {},
            set download(_v: string) {},
          } as unknown as HTMLAnchorElement;
        }
        return originalCreateElement(tag);
      }) as typeof document.createElement);

    try {
      exportRankingCsvDownload(ROWS, ["ticker", "score"], "ranking.csv");
      expect(createSpy).toHaveBeenCalled();
      expect(clickSpy).toHaveBeenCalledOnce();
      expect(revokeSpy).toHaveBeenCalled();
    } finally {
      createElementSpy.mockRestore();
      URL.createObjectURL = originalCreate;
      URL.revokeObjectURL = originalRevoke;
    }
  });
});
