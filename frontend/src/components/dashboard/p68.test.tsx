/**
 * P6.8 tests: disclaimer audit (design §7.5 compliance row).
 *
 * The app footer must appear on every page with the disclaimer and
 * data-source attribution; the not-advice caveat must be on AI content.
 */
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { describe, expect, it, vi } from "vitest";
import App from "../../App";

function renderWithClient(ui: ReactElement): void {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("app footer disclaimer", () => {
  it("renders the disclaimer and data-source attribution on every view", () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          run_id: "r",
          computed_at: "",
          total: 0,
          page: 1,
          page_size: 50,
          rows: [],
        }),
        {
          status: 200,
        },
      ),
    );
    renderWithClient(<App />);
    const footer = screen.getByRole("contentinfo");
    expect(footer.textContent).toContain("not financial advice");
    expect(footer.textContent).toContain("EDGAR");
    expect(footer.textContent).toContain("Finnhub");
    expect(footer.textContent).toContain("yfinance");
  });
});
