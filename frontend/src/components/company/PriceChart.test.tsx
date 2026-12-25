/**
 * PriceChart long-history tests: range options, per-range fetch window,
 * display downsampling, the sr-only table cap, the partial-history note,
 * and SMA computed over the full fetched series.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { PriceBar } from "../../api/company";
import { PriceChart } from "./PriceChart";

const END_MS = Date.UTC(2026, 11, 24);
const DAY_MS = 86_400_000;

/** Daily bars ending 2026-12-24, oldest first, `count` long. */
function makeBars(count: number): PriceBar[] {
  return Array.from({ length: count }, (_, i) => {
    const day = new Date(END_MS - (count - 1 - i) * DAY_MS);
    const price = 100 + (i % 50);
    return {
      date: day.toISOString().slice(0, 10),
      open: price,
      high: price + 1,
      low: price - 1,
      close: price,
      adj_close: price,
      volume: 1_000_000,
    };
  });
}

/** Stub fetch: serves up to `available` bars, honouring `days`. */
function stubFetch(available: number): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn((input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes("/prices")) {
      const days = Number(new URL(url, "http://x").searchParams.get("days"));
      const bars = makeBars(Math.min(available, days));
      return Promise.resolve(
        new Response(JSON.stringify({ ticker: "AAPL", bars }), { status: 200 }),
      );
    }
    return Promise.resolve(
      new Response(JSON.stringify({ ticker: "AAPL", points: [] }), {
        status: 200,
      }),
    );
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderChart(): void {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <PriceChart ticker="AAPL" currency="USD" />
    </QueryClientProvider>,
  );
}

function priceUrls(fetchMock: ReturnType<typeof vi.fn>): string[] {
  return fetchMock.mock.calls
    .map((call) => String(call[0]))
    .filter((url) => url.includes("/prices"));
}

function chartPointCount(): number {
  return Number(
    screen.getByRole("img", { name: /adjusted close/i }).dataset.points,
  );
}

async function chartReady(): Promise<void> {
  await waitFor(() => {
    expect(screen.getByRole("img", { name: /adjusted close/i })).toBeTruthy();
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("PriceChart long history", () => {
  it("offers 1M, 3M, 6M, 1Y, 5Y and 10Y range options", async () => {
    stubFetch(400);
    renderChart();
    await chartReady();
    for (const label of ["1M", "3M", "6M", "1Y", "5Y", "10Y"]) {
      expect(screen.getByRole("button", { name: label })).toBeTruthy();
    }
  });

  it("requests only 365 days for the default and short ranges", async () => {
    const fetchMock = stubFetch(400);
    renderChart();
    await chartReady();
    fireEvent.click(screen.getByRole("button", { name: "3M" }));
    expect(priceUrls(fetchMock)).toEqual([
      "/api/v1/company/AAPL/prices?days=365",
    ]);
  });

  it("requests 1825 days when 5Y is selected", async () => {
    const fetchMock = stubFetch(2000);
    renderChart();
    await chartReady();
    fireEvent.click(screen.getByRole("button", { name: "5Y" }));
    await waitFor(() => {
      expect(priceUrls(fetchMock)).toContain(
        "/api/v1/company/AAPL/prices?days=1825",
      );
    });
  });

  it("requests 3650 days when 10Y is selected", async () => {
    const fetchMock = stubFetch(3650);
    renderChart();
    await chartReady();
    fireEvent.click(screen.getByRole("button", { name: "10Y" }));
    await waitFor(() => {
      expect(priceUrls(fetchMock)).toContain(
        "/api/v1/company/AAPL/prices?days=3650",
      );
    });
  });

  it("keeps the chart mounted while a longer window loads", async () => {
    stubFetch(3650);
    renderChart();
    await chartReady();
    fireEvent.click(screen.getByRole("button", { name: "10Y" }));
    expect(screen.queryByTestId("price-chart-skeleton")).toBeNull();
    expect(screen.getByRole("img", { name: /adjusted close/i })).toBeTruthy();
  });

  it("downsamples a 2500-bar series to at most 700 plotted points", async () => {
    stubFetch(2500);
    renderChart();
    await chartReady();
    fireEvent.click(screen.getByRole("button", { name: "10Y" }));
    await waitFor(() => {
      expect(chartPointCount()).toBeLessThanOrEqual(700);
      expect(chartPointCount()).toBeGreaterThan(300);
    });
  });

  it("caps the sr-only table and says so", async () => {
    stubFetch(2500);
    renderChart();
    await chartReady();
    fireEvent.click(screen.getByRole("button", { name: "10Y" }));
    await waitFor(() => {
      expect(screen.getByText(/most recent 250 trading days/i)).toBeTruthy();
    });
    expect(document.querySelectorAll("table.sr-only tbody tr").length).toBe(
      250,
    );
  });

  it("shows the partial-history note when the series is shorter than the range", async () => {
    stubFetch(800);
    renderChart();
    await chartReady();
    fireEvent.click(screen.getByRole("button", { name: "10Y" }));
    await waitFor(() => {
      expect(
        screen.getByText(/showing the 2\.2 years of history available so far/i),
      ).toBeTruthy();
    });
  });

  it("describes short histories in months", async () => {
    stubFetch(120);
    renderChart();
    await chartReady();
    expect(
      screen.getByText(/showing the 4 months of history available so far/i),
    ).toBeTruthy();
  });

  it("omits the partial-history note when the range is fully covered", async () => {
    stubFetch(3650);
    renderChart();
    await chartReady();
    fireEvent.click(screen.getByRole("button", { name: "10Y" }));
    await waitFor(() => {
      expect(chartPointCount()).toBeLessThanOrEqual(700);
    });
    expect(screen.queryByText(/of history available so far/i)).toBeNull();
  });

  it("computes SMA200 over the full fetched series, not just the visible range", async () => {
    stubFetch(365);
    renderChart();
    await chartReady();
    // 1M is visible (~31 bars) yet the table's last row carries an SMA200.
    fireEvent.click(screen.getByRole("button", { name: "1M" }));
    const rows = document.querySelectorAll("table.sr-only tbody tr");
    const lastCells = rows[rows.length - 1]?.querySelectorAll("td");
    expect(lastCells?.[3]?.textContent).not.toBe("N/A");
    expect(rows.length).toBeLessThan(40);
  });

  it("does not crash on an empty series", async () => {
    stubFetch(0);
    renderChart();
    await waitFor(() => {
      expect(screen.getByText(/no price data available yet/i)).toBeTruthy();
    });
    expect(screen.queryByText(/of history available so far/i)).toBeNull();
  });
});
