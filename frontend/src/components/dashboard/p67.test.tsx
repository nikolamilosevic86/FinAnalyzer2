/**
 * P6.7 tests: in-app help & onboarding (working agreement §4).
 *
 * Covers: the onboarding callout (3 steps, dismissible, persisted),
 * the Help/Docs page with plain-language sections, and the news panel's
 * HowToRead affordance.
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OnboardingCallout } from "./OnboardingCallout";
import { HelpPage } from "../../pages/HelpPage";
import { NewsPanel } from "../news/NewsPanel";
import { HELP } from "../../content/help";

function renderWithClient(ui: ReactElement): void {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("OnboardingCallout", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("renders the three steps when not dismissed", () => {
    renderWithClient(<OnboardingCallout />);
    const list = screen.getByRole("list");
    expect(list.textContent).toContain("ranked list");
    expect(list.textContent).toContain("company page");
    expect(list.textContent).toContain("portfolio");
  });

  it("mentions the Refresh all data button", () => {
    renderWithClient(<OnboardingCallout />);
    expect(screen.getByRole("list").textContent).toContain("Refresh all data");
  });

  it("tells users that results appear as each source finishes", () => {
    renderWithClient(<OnboardingCallout />);
    expect(screen.getByText(HELP.onboardingProgressive)).toBeInTheDocument();
  });

  it("dismisses and persists across reloads", () => {
    renderWithClient(<OnboardingCallout />);
    fireEvent.click(screen.getByRole("button", { name: /dismiss/i }));
    expect(screen.queryByRole("list")).toBeNull();
    // A "reload" is a fresh mount reading localStorage.
    renderWithClient(<OnboardingCallout />);
    expect(screen.queryByRole("list")).toBeNull();
  });
});

describe("HelpPage", () => {
  it("renders plain-language sections for the main features", () => {
    renderWithClient(<HelpPage />);
    // Section headings (unique by role).
    const headings = screen
      .getAllByRole("heading")
      .map((h) => h.textContent ?? "");
    expect(headings).toContain("Portfolio Builder");
    expect(headings).toContain("Compare");
    expect(headings).toContain("How the scoring works");
    expect(headings).toContain("Getting started in five steps");
    expect(headings).toContain("Watchlist and portfolio candidates");
    // The refresh pipeline is documented in plain language.
    expect(screen.getByText(HELP.pipeline)).toBeInTheDocument();
    expect(screen.getByText(HELP.pipelineProgressive)).toBeInTheDocument();
    expect(screen.getByText(HELP.priceChange)).toBeInTheDocument();
    expect(screen.getAllByText(/Refresh all data/).length).toBeGreaterThan(0);
    // The ML model section explains every quality-gate check.
    expect(screen.getByText(HELP.mlQualityGate)).toBeInTheDocument();
    expect(screen.getByText(HELP.mlWinShare)).toBeInTheDocument();
    expect(screen.getByText(HELP.mlSpread)).toBeInTheDocument();
    // The company-page guide covers the financial statements section.
    expect(screen.getByText(HELP.financials)).toBeInTheDocument();
    // The not-advice caveat appears in the docs too.
    expect(
      screen.getAllByText(/not financial advice|not advice/i).length,
    ).toBeGreaterThan(0);
  });
});

describe("NewsPanel help affordance", () => {
  it("has a HowToRead popover on the panel header", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/sentiment-series")) {
          return Promise.resolve(
            new Response(JSON.stringify({ ticker: "AAPL", points: [] }), {
              status: 200,
            }),
          );
        }
        if (url.includes("/news")) {
          return Promise.resolve(
            new Response(JSON.stringify({ ticker: "AAPL", items: [] }), {
              status: 200,
            }),
          );
        }
        return Promise.resolve(new Response("{}", { status: 404 }));
      }),
    );
    renderWithClient(<NewsPanel ticker="AAPL" />);
    const helpButton = await screen.findByRole("button", {
      name: /how to read/i,
    });
    fireEvent.click(helpButton);
    expect(screen.getAllByText(/finbert/i).length).toBeGreaterThan(0);
  });
});
