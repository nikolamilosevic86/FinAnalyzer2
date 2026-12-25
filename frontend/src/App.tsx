/**
 * App shell (P2.12, design §4.6): global navbar (Dashboard · Portfolio ·
 * Compare · Watchlist · Help) and the routed pages. HeroUI v3 needs no
 * provider component — styles come from `@heroui/styles` (see index.css).
 * The navbar lives OUTSIDE the route error boundary so it survives any
 * page failure (design §4.8).
 */
import {
  ArrowLeft,
  Briefcase,
  ChartLine,
  CircleQuestion,
  LayoutCellsLarge,
  ScalesBalanced,
  Star,
} from "@gravity-ui/icons";
import { Button } from "@heroui/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState, type ComponentType, type SVGProps } from "react";
import { DashboardPage } from "./pages/DashboardPage";
import { CompanyPage } from "./pages/CompanyPage";
import { ComparePage } from "./pages/ComparePage";
import { PortfolioPage } from "./pages/PortfolioPage";
import { HelpPage } from "./pages/HelpPage";
import { OnboardingCallout } from "./components/dashboard/OnboardingCallout";
import { RouteErrorBoundary } from "./components/errors/RouteErrorBoundary";
import { ThemeToggle } from "./components/ui/ThemeToggle";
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

const NAV_ITEMS = [
  "Dashboard",
  "Portfolio",
  "Compare",
  "Watchlist",
  "Help",
] as const;
type NavItem = (typeof NAV_ITEMS)[number];

const NAV_ICONS: Record<NavItem, ComponentType<SVGProps<SVGSVGElement>>> = {
  Dashboard: LayoutCellsLarge,
  Portfolio: Briefcase,
  Compare: ScalesBalanced,
  Watchlist: Star,
  Help: CircleQuestion,
};

function Logo() {
  return (
    <span className="flex items-center gap-2.5">
      <span className="from-accent to-success grid size-8 place-items-center rounded-xl bg-gradient-to-br text-white shadow-md">
        <ChartLine className="size-4.5" />
      </span>
      <span className="hidden text-[15px] font-semibold tracking-tight sm:inline">
        FinAnalyzer <span className="text-gradient">2</span>
      </span>
    </span>
  );
}

const COMPANY_PARAM = "company";
const TICKER_PATTERN = /^[A-Z0-9.-]{1,20}$/i;

/**
 * Read the `?company=` deep link from the current URL.
 *
 * Returns:
 *   The upper-cased ticker when it matches the ticker allowlist pattern,
 *   otherwise null — raw query values are never used anywhere else.
 */
function readCompanyFromUrl(): string | null {
  const raw = new URLSearchParams(window.location.search).get(COMPANY_PARAM);
  return raw !== null && TICKER_PATTERN.test(raw) ? raw.toUpperCase() : null;
}

/**
 * Push a history entry with `?company=` set (or removed), preserving all
 * other query params. No-op when the URL already matches.
 */
function writeCompanyToUrl(ticker: string | null): void {
  const params = new URLSearchParams(window.location.search);
  if ((params.get(COMPANY_PARAM) ?? null) === ticker) return;
  if (ticker === null) {
    params.delete(COMPANY_PARAM);
  } else {
    params.set(COMPANY_PARAM, ticker);
  }
  const query = params.toString();
  const url = `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`;
  window.history.pushState(null, "", url);
}

/**
 * The application shell.
 */
export default function App() {
  const [active, setActive] = useState<NavItem>("Dashboard");
  const [selectedTicker, setSelectedTicker] = useState<string | null>(() =>
    readCompanyFromUrl(),
  );
  const [compareTickers, setCompareTickers] = useState<string[]>([]);
  const [watchlistTickers, setWatchlistTickers] = useState<string[]>(() =>
    loadWatchlist(),
  );
  const queryClient = useAppQueryClient();

  // Keep the watchlist view in sync when the user toggles on a company page.
  const openCompany = (ticker: string): void => {
    setSelectedTicker(ticker);
    writeCompanyToUrl(ticker);
    setWatchlistTickers(loadWatchlist());
    window.scrollTo?.({ top: 0, behavior: "smooth" });
  };
  const closeCompany = (): void => {
    setSelectedTicker(null);
    writeCompanyToUrl(null);
  };
  // Browser back/forward: the URL is the source of truth for the open company.
  useEffect(() => {
    const onPopState = (): void => setSelectedTicker(readCompanyFromUrl());
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);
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
      <div className="flex min-h-screen flex-col">
        <div className="glass border-border/60 sticky top-0 z-40 border-b">
          <nav
            aria-label="Primary"
            className="mx-auto flex h-16 max-w-7xl items-center gap-3 px-4 sm:px-6"
          >
            <button
              type="button"
              className="shrink-0 rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-[var(--focus)]"
              onClick={() => {
                setActive("Dashboard");
                closeCompany();
              }}
              aria-label="FinAnalyzer home"
            >
              <Logo />
            </button>
            <div className="mx-auto flex min-w-0 items-center gap-1 overflow-x-auto rounded-full p-1">
              {NAV_ITEMS.map((item) => {
                const Icon = NAV_ICONS[item];
                const isActive = active === item && selectedTicker === null;
                return (
                  <Button
                    key={item}
                    size="sm"
                    variant={isActive ? "secondary" : "ghost"}
                    onPress={() => {
                      setActive(item);
                      // Nav clicks must escape an open company page — otherwise
                      // the selected ticker keeps the company view pinned.
                      closeCompany();
                    }}
                    {...(active === item
                      ? { "aria-current": "page" as const }
                      : {})}
                    className={`rounded-full px-3 ${
                      isActive
                        ? "text-accent bg-accent-soft font-semibold"
                        : "text-muted hover:text-foreground"
                    }`}
                  >
                    <Icon className="size-4" />
                    <span className="sr-only md:not-sr-only">{item}</span>
                  </Button>
                );
              })}
            </div>
            <ThemeToggle />
          </nav>
        </div>

        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 sm:py-8">
          <RouteErrorBoundary
            // A new page or company gets a fresh boundary (no sticky error state).
            key={`${active}:${selectedTicker ?? ""}`}
            ticker={selectedTicker ?? ""}
            onBack={() => {
              setActive("Dashboard");
              closeCompany();
            }}
          >
            {selectedTicker === null && active === "Dashboard" && (
              <div className="mb-6">
                <OnboardingCallout />
              </div>
            )}
            {selectedTicker !== null ? (
              <div className="flex flex-col gap-4">
                <div>
                  <Button
                    size="sm"
                    variant="ghost"
                    onPress={closeCompany}
                    className="text-muted -ml-2"
                  >
                    <ArrowLeft className="size-4" />
                    Back to dashboard
                  </Button>
                </div>
                <CompanyPage
                  ticker={selectedTicker}
                  onCompare={(tickers) => {
                    setCompareTickers(tickers);
                    closeCompany();
                    setActive("Compare");
                  }}
                />
              </div>
            ) : active === "Dashboard" ? (
              <DashboardPage onOpenCompany={openCompany} />
            ) : active === "Compare" ? (
              <ComparePage
                key={compareTickers.join(",")}
                initialTickers={compareTickers}
              />
            ) : active === "Portfolio" ? (
              <PortfolioPage />
            ) : active === "Help" ? (
              <HelpPage />
            ) : (
              <DashboardPage
                title="Watchlist"
                description="The companies you starred, ranked by the latest published scoring run."
                onOpenCompany={openCompany}
                tickerFilter={watchlistTickers}
                emptyMessage={
                  watchlistTickers.length === 0
                    ? "Your watchlist is empty — open a company page and add it."
                    : "No watchlist companies have been scored yet."
                }
              />
            )}
          </RouteErrorBoundary>
        </main>

        <footer role="contentinfo" className="border-border/60 mt-8 border-t">
          <div className="text-muted mx-auto flex max-w-7xl flex-col gap-1.5 px-4 py-6 text-xs sm:px-6">
            <p>
              FinAnalyzer 2 is an information and research tool —{" "}
              <strong className="text-foreground">not financial advice</strong>.
              Model outputs are probabilistic and may be wrong; you are
              responsible for your own investment decisions.
            </p>
            <p>
              Data: SEC EDGAR · Finnhub · yfinance · FRED (free tiers, may be
              delayed or incomplete). Scores are model estimates from historical
              data.
            </p>
          </div>
        </footer>
      </div>
    </QueryClientProvider>
  );
}
