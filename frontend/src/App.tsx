/**
 * App shell (P2.12, design §4.6): global navbar (Dashboard · Portfolio ·
 * Compare · Watchlist) and the routed pages. HeroUI v3 needs no provider
 * component — styles come from the tailwind plugin. The navbar lives
 * OUTSIDE the route error boundary so it survives any page failure
 * (design §4.8).
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { DashboardPage } from "./pages/DashboardPage";
import { CompanyPage } from "./pages/CompanyPage";
import { ComparePage } from "./pages/ComparePage";
import { PortfolioPage } from "./pages/PortfolioPage";
import { HelpPage } from "./pages/HelpPage";
import { OnboardingCallout } from "./components/dashboard/OnboardingCallout";
import { RouteErrorBoundary } from "./components/errors/RouteErrorBoundary";
import { loadWatchlist } from "./lib/watchlist";

/**
 * One QueryClient per App instance (not module-level): a shared client
 * would leak cached responses across mounts — in tests, a success from
 * one test would satisfy the next test's query and mask a failure path.
 */
function useAppQueryClient(): QueryClient {
  return useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            retry: 1, // fetchWithRetry already retries transient failures
            retryDelay: 10, // near-instant backoff (fetchWithRetry handles real backoff)
            staleTime: 60_000,
          },
        },
      }),
  )[0];
}

const NAV_ITEMS = ["Dashboard", "Portfolio", "Compare", "Watchlist", "Help"] as const;

/**
 * The application shell.
 */
export default function App() {
  const [active, setActive] = useState<(typeof NAV_ITEMS)[number]>("Dashboard");
  const [selectedTicker, setSelectedTicker] = useState<string | null>(null);
  const [watchlistTickers, setWatchlistTickers] = useState<string[]>(() => loadWatchlist());
  const queryClient = useAppQueryClient();

  // Keep the watchlist view in sync when the user toggles on a company page.
  const openCompany = (ticker: string): void => {
    setSelectedTicker(ticker);
    setWatchlistTickers(loadWatchlist());
  };
  // Re-read localStorage whenever the watchlist view is shown: toggles on
  // the company page write directly to storage, so the list must refresh
  // on view entry, not only when a company is opened.
  useEffect(() => {
    if (active === "Watchlist") {
      setWatchlistTickers(loadWatchlist());
    }
  }, [active, selectedTicker]);

  return (
    <QueryClientProvider client={queryClient}>
      <div className="min-h-screen bg-background text-foreground">
        <nav
          aria-label="Primary"
          className="flex items-center gap-4 border-b-1 border-default-200 px-4 py-3"
        >
          <span className="font-semibold">FinAnalyzer 2</span>
          {NAV_ITEMS.map((item) => (
            <button
              key={item}
              type="button"
              onClick={() => {
                setActive(item);
                // Nav clicks must escape an open company page — otherwise
                // the selected ticker keeps the company view pinned.
                setSelectedTicker(null);
              }}
              aria-current={active === item ? "page" : undefined}
              className={`rounded-small px-2 py-1 text-small ${
                active === item
                  ? "bg-primary-100 font-medium text-primary-700"
                  : "text-default-600 hover:bg-default-100"
              }`}
            >
              {item}
            </button>
          ))}
        </nav>
        <RouteErrorBoundary ticker={selectedTicker ?? ""}>
          {selectedTicker === null && active === "Dashboard" && <OnboardingCallout />}
          <div className="h-2" />
          {selectedTicker !== null ? (
            <>
              <div className="px-4 pt-4">
                <button
                  type="button"
                  onClick={() => setSelectedTicker(null)}
                  className="rounded-small border-1 border-default-300 px-3 py-1 text-small hover:bg-default-100"
                >
                  ← Back to dashboard
                </button>
              </div>
              <CompanyPage ticker={selectedTicker} />
            </>
          ) : active === "Dashboard" ? (
            <DashboardPage onOpenCompany={openCompany} />
          ) : active === "Compare" ? (
            <ComparePage />
          ) : active === "Portfolio" ? (
            <PortfolioPage />
          ) : active === "Help" ? (
            <HelpPage />
          ) : active === "Watchlist" ? (
            <DashboardPage
              onOpenCompany={openCompany}
              tickerFilter={watchlistTickers}
              emptyMessage={
                watchlistTickers.length === 0
                  ? "Your watchlist is empty — open a company page and add it."
                  : "No watchlist companies have been scored yet."
              }
            />
          ) : (
            <div className="p-8 text-default-500">
              {active} view lands with the next milestone.
            </div>
          )}
        </RouteErrorBoundary>
        <footer
          role="contentinfo"
          className="mt-8 border-t-1 border-default-200 px-4 py-3 text-tiny text-default-500"
        >
          <p>
            FinAnalyzer 2 is an information and research tool — <strong>not financial
            advice</strong>. Model outputs are probabilistic and may be wrong; you are
            responsible for your own investment decisions.
          </p>
          <p className="mt-1">
            Data: SEC EDGAR · Finnhub · yfinance · FRED (free tiers, may be delayed or
            incomplete). Scores are model estimates from historical data.
          </p>
        </footer>
      </div>
    </QueryClientProvider>
  );
}
