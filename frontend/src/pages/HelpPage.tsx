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
            {HELP.gettingStartedSteps.map(({ title, text }) => (
              <li key={title} className="fa-step">
                <span>
                  <strong>{title}</strong> — {text}
                </span>
              </li>
            ))}
          </ol>
        </Section>

        <Section title="Refreshing the data">
          <p>{HELP.universeScope}</p>
          <p>{HELP.pipeline}</p>
          <p>{HELP.pipelineProgressive}</p>
          <p>{HELP.priceChange}</p>
          <p>{HELP.helpPipelineProgress}</p>
        </Section>

        <Section title="How the scoring works">
          <p>{HELP.score}</p>
          <p>{HELP.confidence}</p>
          <p>{HELP.scoreBreakdown}</p>
          <p>{HELP.helpPillars}</p>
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
          <p>{HELP.helpWatchlist}</p>
        </Section>

        <Section title="Portfolio Builder">
          <p>{HELP.portfolioWizard}</p>
          <p>{HELP.portfolioMetrics}</p>
          <p>{HELP.allocationTable}</p>
          <p>{HELP.frontierChart}</p>
          <p>{HELP.correlationHeatmap}</p>
          <p>{HELP.helpPortfolioSaved}</p>
        </Section>

        <Section title="Compare">
          <p>{HELP.peers}</p>
          <p>{HELP.pillarRadar}</p>
          <p>{HELP.helpCompare}</p>
        </Section>

        <Section title="Limitations">
          <p>{HELP.helpLimitationsModel}</p>
          <p>{HELP.helpLimitationsData}</p>
        </Section>

        <p className="text-muted text-xs">{HELP.helpFooter}</p>
      </div>
    </div>
  );
}
