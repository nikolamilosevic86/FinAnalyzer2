/**
 * App shell tests (P2.12): navbar renders, dashboard loads through the
 * ranking hook, error boundary keeps the navbar alive.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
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

const COMPANY_RESPONSE = {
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
    close: 200,
    as_of: "2026-12-22",
    week_52_high: 220,
    week_52_low: 150,
    reason: null,
  },
  fundamentals_as_of: null,
  fundamentals: [],
};

/** Route the company profile vs the ranking; other endpoints 404. */
function mockAppFetch(): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (/\/api\/v1\/company\/[^/?]+$/.test(url)) {
      return new Response(JSON.stringify(COMPANY_RESPONSE), { status: 200 });
    }
    if (url.includes("/ranking")) {
      return new Response(JSON.stringify(RANKING_RESPONSE), { status: 200 });
    }
    return new Response(JSON.stringify({ title: "Not found", status: 404 }), {
      status: 404,
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

describe("App shell", () => {
  it("renders the navbar with the four primary views", () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(RANKING_RESPONSE), { status: 200 }),
    );
    render(<App />);
    expect(
      screen.getByRole("navigation", { name: "Primary" }),
    ).toBeInTheDocument();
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
    vi.spyOn(globalThis, "fetch").mockImplementation(
      async () =>
        new Response(
          JSON.stringify({
            type: "https://finanalyzer2.dev/errors/internal-error",
            title: "Something went wrong",
            detail: "An unexpected error occurred.",
            status: 500,
            correlation_id: "01JGQ9ABCDEF",
          }),
          {
            status: 500,
            headers: { "content-type": "application/problem+json" },
          },
        ),
    );
    render(<App />);
    expect(
      await screen.findByText(
        /couldn't load the ranking/i,
        {},
        { timeout: 4000 },
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/01JGQ9ABCDEF/)).toBeInTheDocument();
    expect(
      screen.getByRole("navigation", { name: "Primary" }),
    ).toBeInTheDocument();
  });

  it("switches to the Portfolio Builder page", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(RANKING_RESPONSE), { status: 200 }),
    );
    render(<App />);
    await userEvent.click(screen.getByRole("button", { name: "Portfolio" }));
    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /optimize/i }),
      ).toBeInTheDocument();
    });
  });
});

describe("App company deep links", () => {
  it("opens the company page from an initial ?company= URL", async () => {
    window.history.replaceState(null, "", "/?company=AAPL");
    mockAppFetch();
    render(<App />);
    expect(
      await screen.findByRole(
        "heading",
        { level: 1, name: /Apple/ },
        { timeout: 4000 },
      ),
    ).toBeInTheDocument();
  });

  it("ignores an invalid ?company= value and shows the dashboard", async () => {
    window.history.replaceState(null, "", "/?company=%3Cscript%3E");
    const fetchMock = mockAppFetch();
    render(<App />);
    expect(
      await screen.findByText("NVDA", {}, { timeout: 4000 }),
    ).toBeInTheDocument();
    const urls = fetchMock.mock.calls.map((call) => String(call[0]));
    expect(urls.some((url) => url.includes("script"))).toBe(false);
  });

  it("pushes ?company=TICKER when a company is opened, preserving other params", async () => {
    window.history.replaceState(null, "", "/?theme=dark");
    vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
    mockAppFetch();
    render(<App />);
    await userEvent.click(
      await screen.findByRole(
        "button",
        { name: "open AAPL company page" },
        { timeout: 4000 },
      ),
    );
    const params = new URLSearchParams(window.location.search);
    expect(params.get("company")).toBe("AAPL");
    expect(params.get("theme")).toBe("dark");
    expect(
      await screen.findByRole("heading", { level: 1, name: /Apple/ }),
    ).toBeInTheDocument();
  });

  it("clears ?company= on a nav click", async () => {
    window.history.replaceState(null, "", "/?company=AAPL");
    mockAppFetch();
    render(<App />);
    await screen.findByRole(
      "heading",
      { level: 1, name: /Apple/ },
      { timeout: 4000 },
    );
    await userEvent.click(screen.getByRole("button", { name: "Help" }));
    expect(new URLSearchParams(window.location.search).has("company")).toBe(
      false,
    );
  });

  it("syncs the open company with browser back/forward (popstate)", async () => {
    window.history.replaceState(null, "", "/?company=AAPL");
    mockAppFetch();
    render(<App />);
    await screen.findByRole(
      "heading",
      { level: 1, name: /Apple/ },
      { timeout: 4000 },
    );
    act(() => {
      window.history.replaceState(null, "", "/");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(
      await screen.findByText("NVDA", {}, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { level: 1, name: /Apple/ }),
    ).toBeNull();
  });
});
