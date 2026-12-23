/**
 * FinancialsPanel tests: annual SEC statement table + revenue/net-income
 * chart with margin toggle, N/A for missing values, empty state with the
 * backend reason, error card on failure.
 */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FinancialsPanel } from "./FinancialsPanel";
import type { FinancialPeriod, FinancialsResponse } from "../../api/company";

const FY2026: FinancialPeriod = {
  period: "FY2026",
  period_end: "2026-09-27",
  filed_at: "2026-10-31T00:00:00+00:00",
  revenue: 478_834_000_000,
  gross_profit: 233_670_000_000,
  operating_income: 150_000_000_000,
  net_income: 120_500_000_000,
  eps_diluted: 8.98,
  operating_cash_flow: 130_000_000_000,
  total_assets: 380_000_000_000,
  total_liabilities: 300_000_000_000,
  stockholders_equity: 80_000_000_000,
  shares_outstanding: 15_200_000_000,
  gross_margin: 0.488,
  operating_margin: 0.3133,
  net_margin: 0.2517,
  roe: 1.506,
};

const FY2025: FinancialPeriod = {
  ...FY2026,
  period: "FY2025",
  period_end: "2025-09-28",
  filed_at: null,
  revenue: 416_161_000_000,
  eps_diluted: null,
  gross_margin: null,
};

const RESPONSE: FinancialsResponse = {
  ticker: "AAPL",
  currency: "USD",
  source: "edgar",
  periods: [FY2026, FY2025],
  reason: null,
};

function renderWithClient(ui: ReactElement): void {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

function mockFetch(body: unknown, status = 200): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn(
    async () => new Response(JSON.stringify(body), { status }),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("FinancialsPanel", () => {
  it("fetches the financials endpoint for the ticker", async () => {
    const fetchMock = mockFetch(RESPONSE);
    renderWithClient(<FinancialsPanel ticker="AAPL" />);
    await screen.findByRole("table", { name: /financial statements/i });
    expect(String(fetchMock.mock.calls[0]?.[0])).toBe(
      "/api/v1/company/AAPL/financials",
    );
  });

  it("renders one column per fiscal year, oldest to newest", async () => {
    mockFetch(RESPONSE);
    renderWithClient(<FinancialsPanel ticker="AAPL" />);
    const table = await screen.findByRole("table", {
      name: /financial statements/i,
    });
    const headers = within(table)
      .getAllByRole("columnheader")
      .map((th) => th.textContent);
    expect(headers).toEqual(["Metric", "FY2025", "FY2026"]);
  });

  it("formats values in the reporting currency and margins as percentages", async () => {
    mockFetch(RESPONSE);
    renderWithClient(<FinancialsPanel ticker="AAPL" />);
    const table = await screen.findByRole("table", {
      name: /financial statements/i,
    });
    const revenueRow = within(table).getByRole("row", { name: /^Revenue/ });
    expect(within(revenueRow).getByText("$478.83B")).toBeInTheDocument();
    expect(within(revenueRow).getByText("$416.16B")).toBeInTheDocument();
    const epsRow = within(table).getByRole("row", { name: /EPS \(diluted\)/ });
    expect(within(epsRow).getByText("$8.98")).toBeInTheDocument();
    const marginRow = within(table).getByRole("row", { name: /Gross margin/ });
    expect(within(marginRow).getByText("48.8%")).toBeInTheDocument();
    const sharesRow = within(table).getByRole("row", {
      name: /Shares outstanding/,
    });
    expect(within(sharesRow).getAllByText("15.2B")).toHaveLength(2);
    for (const label of [
      "Gross profit",
      "Operating income",
      "Net income",
      "Operating cash flow",
      "Total assets",
      "Total liabilities",
      "Equity",
      "Operating margin",
      "Net margin",
      "ROE",
    ]) {
      expect(
        within(table).getByRole("rowheader", { name: label }),
      ).toBeInTheDocument();
    }
  });

  it("uses the security's reporting currency, not USD", async () => {
    mockFetch({ ...RESPONSE, currency: "EUR" });
    renderWithClient(<FinancialsPanel ticker="SAP.DE" />);
    const table = await screen.findByRole("table", {
      name: /financial statements/i,
    });
    const revenueRow = within(table).getByRole("row", { name: /^Revenue/ });
    expect(within(revenueRow).getByText("€478.83B")).toBeInTheDocument();
  });

  it("renders N/A for missing values, never 0 or blank", async () => {
    mockFetch(RESPONSE);
    renderWithClient(<FinancialsPanel ticker="AAPL" />);
    const table = await screen.findByRole("table", {
      name: /financial statements/i,
    });
    const epsRow = within(table).getByRole("row", { name: /EPS \(diluted\)/ });
    expect(within(epsRow).getByText("N/A")).toBeInTheDocument();
    const marginRow = within(table).getByRole("row", { name: /Gross margin/ });
    expect(within(marginRow).getByText("N/A")).toBeInTheDocument();
  });

  it("shows the backend reason when no periods are available", async () => {
    mockFetch({ ...RESPONSE, periods: [], reason: "no statements synced yet" });
    renderWithClient(<FinancialsPanel ticker="AAPL" />);
    expect(
      await screen.findByText(/no statements synced yet/),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("table", { name: /financial statements/i }),
    ).toBeNull();
  });

  it("exposes the chart as a labelled image with an sr-only data table", async () => {
    mockFetch(RESPONSE);
    renderWithClient(<FinancialsPanel ticker="AAPL" />);
    expect(
      await screen.findByRole("img", {
        name: /revenue and net income per fiscal year for AAPL/i,
      }),
    ).toBeInTheDocument();
    const fallbacks = screen.getAllByRole("table", {
      name: /revenue and net income per fiscal year/i,
    });
    expect(fallbacks).toHaveLength(2);
    for (const fallback of fallbacks) {
      expect(within(fallback).getByText("FY2025")).toBeInTheDocument();
    }
  });

  it("switches the chart to margins via the series toggle", async () => {
    mockFetch(RESPONSE);
    renderWithClient(<FinancialsPanel ticker="AAPL" />);
    await screen.findByRole("img", { name: /revenue and net income/i });
    await userEvent.click(screen.getByRole("button", { name: "Margins" }));
    expect(
      screen.getByRole("img", {
        name: /gross, operating and net margin per fiscal year for AAPL/i,
      }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Margins" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("shows a loading skeleton while the request is pending", () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise<Response>(() => undefined)),
    );
    renderWithClient(<FinancialsPanel ticker="AAPL" />);
    expect(screen.getByTestId("financials-skeleton")).toBeInTheDocument();
  });

  it("shows the panel error card when the request fails", async () => {
    mockFetch({ title: "Not found", status: 404 }, 404);
    renderWithClient(<FinancialsPanel ticker="AAPL" />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /could not load financial statements/i,
    );
  });
});
