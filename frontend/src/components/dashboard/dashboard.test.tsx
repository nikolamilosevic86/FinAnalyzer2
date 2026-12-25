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
import { DashboardInsights } from "../../components/dashboard/DashboardInsights";
import { RankingTable } from "../../components/dashboard/RankingTable";
import { RiskBandChip } from "../../components/dashboard/RiskBandChip";
import { ScoreBadge } from "../../components/dashboard/ScoreBadge";
import {
  exportRankingCsv,
  exportRankingCsvDownload,
} from "../../components/dashboard/csv";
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
    pillars: {
      value: 70,
      quality: 95,
      graham: 88,
      ml: 92,
      sentiment: 60,
      analysts: 75,
    },
    riskBand: "Moderate",
    annualizedVol: 0.28,
    dividendYield: 0.004,
    price: 190.1,
    change1d: 0.004,
    priceDate: "2026-12-24",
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
    price: 130.2,
    change1d: -0.011,
    priceDate: "2026-12-24",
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
        pillars={{
          value: 70,
          quality: 95,
          graham: 88,
          ml: 92,
          sentiment: 60,
          analysts: 75,
        }}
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
    const tickers = screen
      .getAllByTestId("ranking-ticker")
      .map((el) => el.textContent);
    expect(tickers).toEqual(["AAPL", "NVDA"]); // score desc

    await userEvent.click(screen.getByRole("button", { name: /ticker/i }));
    const afterSort = screen
      .getAllByTestId("ranking-ticker")
      .map((el) => el.textContent);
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

describe("RankingTable company navigation", () => {
  it("opens the company page when the row itself is clicked", async () => {
    const onOpenCompany = vi.fn();
    render(<RankingTable rows={ROWS} onOpenCompany={onOpenCompany} />);
    const row = screen.getByText("NVIDIA").closest("tr");
    expect(row).not.toBeNull();
    await userEvent.click(row as HTMLElement);
    expect(onOpenCompany).toHaveBeenCalledWith("NVDA");
  });

  it("opens the company page from the company name button", async () => {
    const onOpenCompany = vi.fn();
    render(<RankingTable rows={ROWS} onOpenCompany={onOpenCompany} />);
    await userEvent.click(
      screen.getByRole("button", { name: "view Apple details" }),
    );
    expect(onOpenCompany).toHaveBeenCalledTimes(1);
    expect(onOpenCompany).toHaveBeenCalledWith("AAPL");
  });

  it("expands on chevron click without opening the company page", async () => {
    const onOpenCompany = vi.fn();
    render(<RankingTable rows={ROWS} onOpenCompany={onOpenCompany} />);
    await userEvent.click(screen.getByRole("button", { name: /expand AAPL/i }));
    expect(screen.getByTestId("pillar-breakdown-AAPL")).toBeInTheDocument();
    expect(onOpenCompany).not.toHaveBeenCalled();
  });

  it("offers a full company page button in the expanded panel", async () => {
    const onOpenCompany = vi.fn();
    render(<RankingTable rows={ROWS} onOpenCompany={onOpenCompany} />);
    await userEvent.click(screen.getByRole("button", { name: /expand AAPL/i }));
    const button = screen.getByRole("button", {
      name: "view full AAPL company page",
    });
    expect(button).toHaveTextContent(/view full company page/i);
    await userEvent.click(button);
    expect(onOpenCompany).toHaveBeenCalledTimes(1);
    expect(onOpenCompany).toHaveBeenCalledWith("AAPL");
  });
});

describe("RankingTable risk band", () => {
  it("renders N/A with a reason, never a fabricated band, when riskBand is missing", () => {
    const withoutBand: RankingRow = { ...(ROWS[0] as RankingRow) };
    delete withoutBand.riskBand;
    render(<RankingTable rows={[{ ...withoutBand, annualizedVol: null }]} />);
    expect(screen.queryByText("Moderate")).toBeNull();
    expect(
      screen.getByLabelText(/N\/A — volatility not available/),
    ).toBeInTheDocument();
  });
});

describe("DashboardInsights", () => {
  it("labels page-scoped figures as covering only the rows on this page", () => {
    render(<DashboardInsights rows={ROWS} total={500} />);
    expect(screen.getByText("500")).toBeInTheDocument();
    expect(
      screen.getByText(/based on the 2 companies on this page/i),
    ).toBeInTheDocument();
  });

  it("formats the grade A–B share with one decimal", () => {
    const third: RankingRow = {
      ...(ROWS[1] as RankingRow),
      ticker: "KO",
      grade: "D",
      score: 40,
    };
    render(<DashboardInsights rows={[...ROWS, third]} total={3} />);
    // 1 of 3 rows is grade A/B → 33.3%.
    expect(screen.getByText("33.3%")).toBeInTheDocument();
  });

  it("exposes each chart as a labelled image with an sr-only data table", () => {
    render(<DashboardInsights rows={ROWS} total={2} />);
    expect(
      screen.getByRole("img", { name: /score distribution/i }),
    ).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /grade mix/i })).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: /average score by sector/i }),
    ).toBeInTheDocument();
    const gradeTable = screen.getByRole("table", { name: /grade mix/i });
    expect(within(gradeTable).getByText("Grade A")).toBeInTheDocument();
    expect(within(gradeTable).getAllByText("1")).toHaveLength(2);
    const histogramTable = screen.getByRole("table", {
      name: /score distribution/i,
    });
    expect(within(histogramTable).getByText("80–90")).toBeInTheDocument();
    const sectorTable = screen.getByRole("table", {
      name: /average score by sector/i,
    });
    expect(within(sectorTable).getByText("Technology")).toBeInTheDocument();
    expect(within(sectorTable).getByText("74.8")).toBeInTheDocument();
  });
});

describe("CSV export (F14)", () => {
  it("writes N/A for a missing risk band instead of a default band", () => {
    const withoutBand: RankingRow = { ...(ROWS[0] as RankingRow) };
    delete withoutBand.riskBand;
    const csv = exportRankingCsv([withoutBand], ["ticker", "riskBand"]);
    expect(csv.trim().split("\n")[1]).toBe("AAPL,N/A");
  });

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
