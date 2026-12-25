/**
 * HelpPage — the in-app documentation (P6.7, working agreement §4).
 *
 * Plain-language pages for the main features: what it shows, how to
 * interpret it, limitations. Financial terms follow the design doc's
 * glossary; every claim is hedged and the not-advice caveat is visible.
 */
import {
  ArrowsRotateRight,
  BookOpen,
  Briefcase,
  ChartColumn,
  CircleInfo,
  Rocket,
  ScalesBalanced,
  ShieldExclamation,
  Star,
} from "@gravity-ui/icons";
import { Card } from "@heroui/react";
import type { ComponentType, SVGProps } from "react";
import { HELP } from "../content/help";
import { PageHeader } from "../components/ui/PageHeader";

const SECTIONS: {
  title: string;
  icon: ComponentType<SVGProps<SVGSVGElement>>;
}[] = [
  { title: "Getting started in five steps", icon: Rocket },
  { title: "Refreshing the data", icon: ArrowsRotateRight },
  { title: "How the scoring works", icon: ChartColumn },
  { title: "The ML model", icon: ChartColumn },
  { title: "Reading a company page", icon: BookOpen },
  { title: "Watchlist and portfolio candidates", icon: Star },
  { title: "Portfolio Builder", icon: Briefcase },
  { title: "Compare", icon: ScalesBalanced },
  { title: "Limitations", icon: ShieldExclamation },
];

const slug = (title: string) => title.toLowerCase().replace(/[^a-z0-9]+/g, "-");

/** One docs section. */
function Section({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  const Icon = SECTIONS.find((s) => s.title === title)?.icon ?? CircleInfo;
  return (
    <section aria-label={title} id={slug(title)} className="scroll-mt-24">
      <Card className="border-border/60 gap-3 border p-6">
        <div className="flex items-center gap-3">
          <span className="bg-accent-soft text-accent-soft-foreground grid size-9 place-items-center rounded-xl">
            <Icon className="size-4.5" />
          </span>
          <h2 className="text-lg font-semibold tracking-tight">{title}</h2>
        </div>
        <div className="text-foreground/80 space-y-3 text-sm leading-relaxed [&_strong]:text-foreground">
          {children}
        </div>
      </Card>
    </section>
  );
}

/** The Help/Docs page. */
export function HelpPage() {
  return (
    <div className="grid gap-8 lg:grid-cols-[220px_1fr]">
      <aside className="hidden lg:block">
        <nav
          aria-label="Help sections"
          className="sticky top-24 flex flex-col gap-0.5"
        >
          <p className="text-muted mb-2 px-3 text-xs font-semibold tracking-wider uppercase">
            On this page
          </p>
          {SECTIONS.map(({ title, icon: Icon }) => (
            <a
              key={title}
              href={`#${slug(title)}`}
              className="text-muted hover:text-foreground hover:bg-surface-secondary flex items-center gap-2 rounded-lg px-3 py-1.5 text-sm transition-colors"
            >
              <Icon className="size-3.5 shrink-0" />
              <span className="truncate">{title}</span>
            </a>
          ))}
        </nav>
      </aside>

      <div className="flex min-w-0 flex-col gap-5">
        <PageHeader
          eyebrow="Documentation"
          title={<>Help &amp; docs</>}
          description="Plain-language guides to every screen: what it shows, how to read it, and where its limits are."
        />

        <Section title="Getting started in five steps">
          <ol className="fa-steps">
            <li className="fa-step">
              <span>
                <strong>Load the data</strong> — on a fresh install, press{" "}
                <strong>Refresh all data</strong> at the top of the Dashboard
                (see "Refreshing the data" below). Then, on the Dashboard,
                filter by universe or sector and sort by score. Click ★ on a row
                to add it to your watchlist (stored in this browser).
              </span>
            </li>
            <li className="fa-step">
              <span>
                <strong>Research a company</strong> — click a row (or its name)
                to open its dashboard: fundamentals, annual financial
                statements, news, analysts and peers. The score breakdown shows
                exactly why it scores what it does. The page address is
                shareable and the browser back button returns you to the list.
              </span>
            </li>
            <li className="fa-step">
              <span>
                <strong>Compare finalists</strong> — from the peer panel or the
                Compare tab, put 2–4 names side by side.
              </span>
            </li>
            <li className="fa-step">
              <span>
                <strong>Build a portfolio</strong> — the Portfolio tab runs the
                optimizer over the scored pool; review the allocation, frontier,
                and risk decomposition.
              </span>
            </li>
            <li className="fa-step">
              <span>
                <strong>Export</strong> — the Dashboard and the allocation table
                both export CSV of exactly what you see.
              </span>
            </li>
          </ol>
        </Section>

        <Section title="Refreshing the data">
          <p>{HELP.universeScope}</p>
          <p>{HELP.pipeline}</p>
          <p>{HELP.pipelineProgressive}</p>
          <p>{HELP.priceChange}</p>
          <p>
            While a run is active the panel shows a progress bar and the current
            step; "Show details" lists every stage with how many items are done
            and how many failed. You can keep browsing the Dashboard meanwhile —
            it updates by itself whenever new results are published. If a run
            fails or is stopped, the data collected so far is still shown and
            you can start a new run at any time.
          </p>
        </Section>

        <Section title="How the scoring works">
          <p>{HELP.score}</p>
          <p>{HELP.confidence}</p>
          <p>{HELP.scoreBreakdown}</p>
          <p>
            The six pillars are: ML model votes, Value (valuation multiples vs.
            the sector), Quality (financial-strength checks), Graham (intrinsic
            value vs. price), Sentiment (news tone), and Analysts (covering
            analysts' consensus). Each pillar is normalized 0–100 and weighted;
            the weights are visible in the score breakdown. A company with more
            than three missing pillars gets no composite score at all — the row
            is greyed out rather than carrying a misleading number.
          </p>
        </Section>

        <Section title="The ML model">
          <p>{HELP.mlPanel}</p>
          <p>{HELP.mlAuc}</p>
          <p>{HELP.mlQualityGate}</p>
          <p>{HELP.mlWinShare}</p>
          <p>{HELP.mlSpread}</p>
          <p>{HELP.mlYearChart}</p>
          <p>{HELP.mlFeatureImportance}</p>
          <p>{HELP.mlUseModel}</p>
        </Section>

        <Section title="Reading a company page">
          <p>{HELP.priceChartCompany}</p>
          <p>{HELP.fundamentalsGrid}</p>
          <p>{HELP.financials}</p>
          <p>{HELP.intrinsicValue}</p>
          <p>{HELP.modelVotes}</p>
          <p>{HELP.sentimentChart}</p>
          <p>{HELP.aspectChips}</p>
          <p>{HELP.analystDistribution}</p>
          <p>{HELP.insiderSummary}</p>
          <p>{HELP.analysisTabs}</p>
          <p>{HELP.peers}</p>
        </Section>

        <Section title="Watchlist and portfolio candidates">
          <p>
            The ★ watchlist and the "+ Add to portfolio candidates" button both
            persist in this browser (no account needed). The watchlist filters
            the Dashboard to your saved names; candidates are surfaced on the
            Portfolio page as a research starting point — the optimizer still
            draws from the whole scored pool.
          </p>
        </Section>

        <Section title="Portfolio Builder">
          <p>{HELP.portfolioWizard}</p>
          <p>{HELP.portfolioMetrics}</p>
          <p>{HELP.allocationTable}</p>
          <p>{HELP.frontierChart}</p>
          <p>{HELP.correlationHeatmap}</p>
          <p>
            Every optimization is saved automatically; the list below the
            results reloads any saved portfolio identically, and "Export CSV"
            downloads the allocation (ticker, weight, sector, share of risk).
          </p>
        </Section>

        <Section title="Compare">
          <p>{HELP.peers}</p>
          <p>{HELP.pillarRadar}</p>
          <p>
            Enter 2–4 comma-separated tickers. Each metric row highlights the
            best value (direction-aware: lower is better for valuation
            multiples, higher for yields and scores). Market caps are shown in
            each company's reporting currency; when the currencies differ, the
            market-cap "best" chip is suppressed rather than mis-ranked without
            FX.
          </p>
        </Section>

        <Section title="Limitations">
          <p>
            Every number in this app is a model estimate computed from
            historical data. Models can be wrong; past patterns do not guarantee
            future outcomes. The app makes no predictions and gives no advice —
            use it to structure your own research.
          </p>
          <p>
            Data comes from free-tier sources (EDGAR, Finnhub, yfinance, FRED)
            and may be delayed or incomplete; gaps are always labeled N/A with a
            reason rather than shown as zero.
          </p>
        </Section>

        <p className="text-muted text-xs">
          Not financial advice. Model estimates, historically grounded — see the
          design document's glossary for term definitions.
        </p>
      </div>
    </div>
  );
}
