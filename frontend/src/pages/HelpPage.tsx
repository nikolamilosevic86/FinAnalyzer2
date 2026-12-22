/**
 * HelpPage — the in-app documentation (P6.7, working agreement §4).
 *
 * Plain-language pages for the main features: what it shows, how to
 * interpret it, limitations. Financial terms follow the design doc's
 * glossary; every claim is hedged and the not-advice caveat is visible.
 */
import { HELP } from "../content/help";

/** One docs section. */
function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section aria-label={title} className="rounded-large border-1 border-default-200 bg-content1 p-4">
      <h2 className="text-medium font-medium">{title}</h2>
      <div className="mt-2 space-y-2 text-small text-default-700">{children}</div>
    </section>
  );
}

/** The Help/Docs page. */
export function HelpPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-4 p-4">
      <h1 className="text-large font-semibold">Help &amp; docs</h1>

      <Section title="How the scoring works">
        <p>{HELP.score}</p>
        <p>{HELP.confidence}</p>
        <p>{HELP.scoreBreakdown}</p>
        <p>
          The six pillars are: ML model votes, Value (valuation multiples vs. the sector),
          Quality (financial-strength checks), Graham (intrinsic value vs. price), Sentiment
          (news tone), and Analysts (covering analysts' consensus). Each pillar is normalized
          0–100 and weighted; the weights are visible in the score breakdown.
        </p>
      </Section>

      <Section title="Reading a company page">
        <p>{HELP.fundamentalsGrid}</p>
        <p>{HELP.intrinsicValue}</p>
        <p>{HELP.modelVotes}</p>
        <p>{HELP.sentimentScore}</p>
        <p>{HELP.analystDistribution}</p>
        <p>{HELP.insiderSummary}</p>
      </Section>

      <Section title="Portfolio Builder">
        <p>{HELP.portfolioWizard}</p>
        <p>{HELP.portfolioMetrics}</p>
        <p>{HELP.allocationTable}</p>
        <p>{HELP.frontierChart}</p>
        <p>{HELP.correlationHeatmap}</p>
      </Section>

      <Section title="Compare">
        <p>{HELP.peers}</p>
        <p>{HELP.pillarRadar}</p>
      </Section>

      <Section title="Limitations">
        <p>
          Every number in this app is a model estimate computed from historical data. Models can
          be wrong; past patterns do not guarantee future outcomes. The app makes no predictions
          and gives no advice — use it to structure your own research.
        </p>
        <p>
          Data comes from free-tier sources (EDGAR, Finnhub, yfinance, FRED) and may be delayed
          or incomplete; gaps are always labeled N/A with a reason rather than shown as zero.
        </p>
      </Section>

      <p className="text-tiny text-default-500">
        Not financial advice. Model estimates, historically grounded — see the design document's
        glossary for term definitions.
      </p>
    </div>
  );
}
