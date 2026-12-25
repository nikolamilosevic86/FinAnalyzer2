/**
 * News feed + sentiment chart tests (P4.6, design §4.5, §6.4).
 *
 * - NewsFeedItem: color + emoji + number (never color-only), aspect
 *   chips, source links with rel="noopener noreferrer" (external,
 *   attacker-influenceable).
 * - SentimentTimeChart: line + bars with ARIA labels + data-table
 *   fallback, hover tooltip (date/mean/count), click-a-day filters the
 *   news feed below with a clearable filter, empty state text.
 * - Window selector: 30/90/365 days.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { NewsFeedItem } from "../../components/news/NewsFeedItem";
import { NewsPanel } from "../../components/news/NewsPanel";
import type { NewsFeedResponse, SentimentSeriesResponse } from "../../api/news";

// ---------------------------------------------------------------------------
// Fixtures
// ---------------------------------------------------------------------------

const FEED: NewsFeedResponse = {
  ticker: "AAPL",
  total: 3,
  items: [
    {
      news_id: "n1",
      title: "Apple beats earnings expectations",
      url: "https://example.com/aapl/1",
      publisher: "Example Wire",
      published_at: "2026-12-22T10:00:00+00:00",
      sentiment: {
        score: 0.62,
        label: "pos",
        aspects: [{ aspect: "Earnings", polarity: 0.56, relevance: 0.9 }],
        model_name: "finbert",
        model_version: "ProsusAI/finbert",
      },
    },
    {
      news_id: "n2",
      title: "Apple guidance unchanged for next quarter",
      url: "https://example.com/aapl/2",
      publisher: "Example Wire",
      published_at: "2026-12-21T09:00:00+00:00",
      sentiment: {
        score: 0.05,
        label: "neu",
        aspects: [{ aspect: "Guidance", polarity: 0.04, relevance: 0.7 }],
        model_name: "finbert",
        model_version: "ProsusAI/finbert",
      },
    },
    {
      news_id: "n3",
      title: "DOJ opens antitrust probe into App Store",
      url: "https://example.com/aapl/3",
      publisher: "Example Wire",
      published_at: "2026-12-20T08:00:00+00:00",
      sentiment: {
        score: -0.55,
        label: "neg",
        aspects: [
          { aspect: "Litigation/Regulatory", polarity: -0.5, relevance: 0.85 },
        ],
        model_name: "finbert",
        model_version: "ProsusAI/finbert",
      },
    },
  ],
};

const SERIES: SentimentSeriesResponse = {
  ticker: "AAPL",
  points: [
    { date: "2026-12-20", mean_sentiment: -0.55, article_count: 1 },
    { date: "2026-12-21", mean_sentiment: 0.05, article_count: 1 },
    { date: "2026-12-22", mean_sentiment: 0.62, article_count: 1 },
  ],
};

function renderWithClient(ui: ReactElement): QueryClient {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
  return client;
}

// Named fixture items (noUncheckedIndexedAccess-safe: no bare indexing).
const POSITIVE_ITEM = FEED.items[0];
const NEUTRAL_ITEM = FEED.items[1];
const NEGATIVE_ITEM = FEED.items[2];

if (!POSITIVE_ITEM || !NEUTRAL_ITEM || !NEGATIVE_ITEM) {
  throw new Error("fixture items missing");
}

// ---------------------------------------------------------------------------
// NewsFeedItem
// ---------------------------------------------------------------------------

describe("NewsFeedItem", () => {
  it("renders color + emoji + number (never color-only)", () => {
    render(<NewsFeedItem item={POSITIVE_ITEM} />);
    const positive = screen.getByTestId("news-item-n1");
    // The sentiment is conveyed three ways: emoji, numeric score, label.
    expect(positive.textContent).toContain("🟢");
    expect(positive.textContent).toContain("+0.62");
    expect(positive.textContent).toContain("positive");
  });

  it("renders negative items with the red emoji and minus score", () => {
    render(<NewsFeedItem item={NEGATIVE_ITEM} />);
    const negative = screen.getByTestId("news-item-n3");
    expect(negative.textContent).toContain("🔴");
    expect(negative.textContent).toContain("-0.55");
    expect(negative.textContent).toContain("negative");
  });

  it("renders neutral items with the white emoji", () => {
    render(<NewsFeedItem item={NEUTRAL_ITEM} />);
    const neutral = screen.getByTestId("news-item-n2");
    expect(neutral.textContent).toContain("⚪");
  });

  it("renders aspect chips", () => {
    render(<NewsFeedItem item={POSITIVE_ITEM} />);
    expect(screen.getByText("Earnings")).toBeTruthy();
  });

  it("renders source links with noopener noreferrer", () => {
    render(<NewsFeedItem item={POSITIVE_ITEM} />);
    const link = screen.getByRole("link", { name: /apple beats/i });
    expect(link.getAttribute("rel")).toContain("noopener");
    expect(link.getAttribute("rel")).toContain("noreferrer");
    expect(link.getAttribute("href")).toBe("https://example.com/aapl/1");
  });

  it("renders the publisher and date", () => {
    render(<NewsFeedItem item={POSITIVE_ITEM} />);
    expect(screen.getByText(/Example Wire/)).toBeTruthy();
    expect(screen.getByText(/2026-12-22/)).toBeTruthy();
  });
});

// ---------------------------------------------------------------------------
// NewsPanel (chart + feed + day filter)
// ---------------------------------------------------------------------------

describe("NewsPanel", () => {
  beforeEach(() => {
    vi.unstubAllGlobals();
  });

  function mockFetch(): void {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/sentiment-series")) {
          return Promise.resolve(
            new Response(JSON.stringify(SERIES), { status: 200 }),
          );
        }
        if (url.includes("/news")) {
          return Promise.resolve(
            new Response(JSON.stringify(FEED), { status: 200 }),
          );
        }
        return Promise.resolve(new Response("{}", { status: 404 }));
      }),
    );
  }

  it("renders the chart with ARIA label and the feed below", async () => {
    mockFetch();
    renderWithClient(<NewsPanel ticker="AAPL" />);
    await waitFor(() => {
      expect(screen.getByTestId("news-item-n1")).toBeTruthy();
    });
    expect(screen.getByRole("img", { name: /sentiment/i })).toBeTruthy();
  });

  it("renders the data-table fallback for the chart", async () => {
    mockFetch();
    renderWithClient(<NewsPanel ticker="AAPL" />);
    await waitFor(() => {
      expect(screen.getByTestId("news-item-n1")).toBeTruthy();
    });
    // The sr-only table exposes the underlying points (queried inside
    // the table — the chart's axis ticks also render the dates).
    const cell = screen.getByText(/2026-12-20/, { selector: "td button" });
    expect(cell.closest("table")).toBeTruthy();
  });

  it("clicking a day filters the news feed with a clearable filter", async () => {
    mockFetch();
    renderWithClient(<NewsPanel ticker="AAPL" />);
    await waitFor(() => {
      expect(screen.getByTestId("news-item-n1")).toBeTruthy();
    });
    // Keyboard/screen-reader path: a real button per day in the data-table fallback.
    const dayButton = screen.getByRole("button", {
      name: /show news from 2026-12-20/i,
    });
    expect(dayButton.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(dayButton);
    await waitFor(() => {
      expect(screen.queryByTestId("news-item-n1")).toBeNull();
      expect(screen.getByTestId("news-item-n3")).toBeTruthy();
    });
    // Clear the filter — the full feed returns.
    fireEvent.click(screen.getByRole("button", { name: /clear/i }));
    await waitFor(() => {
      expect(screen.getByTestId("news-item-n1")).toBeTruthy();
    });
  });

  it("renders the empty state text when there is no news", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve(
          new Response(
            JSON.stringify({ ticker: "EMPTY", total: 0, items: [] }),
            { status: 200 },
          ),
        ),
      ),
    );
    renderWithClient(<NewsPanel ticker="EMPTY" />);
    await waitFor(() => {
      expect(screen.getByText(/no news/i)).toBeTruthy();
    });
  });

  it("renders the error state with retry on fetch failure", async () => {
    // 500 is non-retryable by design (§4.8: only 502/503/504 retry), so
    // the error card renders immediately instead of after backoff.
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve(new Response("{}", { status: 500 }))),
    );
    renderWithClient(<NewsPanel ticker="AAPL" />);
    // The PanelErrorCard renders an error message; the retry affordance
    // is a button or a link.
    await waitFor(() => {
      const retry =
        screen.queryByRole("button", { name: /retry/i }) ??
        screen.queryByRole("link", { name: /retry/i });
      expect(retry).toBeTruthy();
    });
  });

  it("offers the 30/90/365-day window selector", async () => {
    mockFetch();
    renderWithClient(<NewsPanel ticker="AAPL" />);
    await waitFor(() => {
      expect(screen.getByTestId("news-item-n1")).toBeTruthy();
    });
    for (const days of ["30", "90", "365"]) {
      expect(screen.getByRole("button", { name: `${days}d` })).toBeTruthy();
    }
  });

  it("refetches with the selected window", async () => {
    mockFetch();
    renderWithClient(<NewsPanel ticker="AAPL" />);
    await waitFor(() => {
      expect(screen.getByTestId("news-item-n1")).toBeTruthy();
    });
    fireEvent.click(screen.getByRole("button", { name: "365d" }));
    await waitFor(() => {
      expect(
        (fetch as ReturnType<typeof vi.fn>).mock.calls.some((call) =>
          String(call[0]).includes("window_days=365"),
        ),
      ).toBe(true);
    });
  });
});
