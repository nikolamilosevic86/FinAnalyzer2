/**
 * Central help content (design §4.5): every user-visible explanation
 * lives here — never inline per-screen strings — so copy is reviewable
 * and consistent. Tone: numbers first, plain language, hedged claims.
 */
export const HELP = {
  score:
    "The composite score blends six pillars (0–100, higher = more attractive per the model). It is a model estimate, not advice — see the breakdown for each pillar's contribution.",
  confidence:
    "How many of the six pillars had data for this company. A partial set (e.g. 4/6) means the weights were re-normalized over the available pillars — the score is still comparable, but less certain.",
  riskBand:
    "Annualized volatility of the last year of daily returns: Low < 20%, Moderate 20–35%, High > 35%. Historical volatility is not a prediction of future risk.",
  riskBandUnavailable: "N/A — volatility not available",
  dividendYield:
    "Trailing twelve-month dividends divided by the current price, in the company's reporting currency. N/A means the company pays no dividend or the data is unavailable.",
  noScoringRunTitle: "No scoring run has been published yet.",
  noScoringRunBody:
    'Press "Refresh all data" above to fetch prices, filings and news and build the first ranking. It can take tens of minutes; companies appear here as soon as their data is downloaded (prices first, scores later). The nightly sync also fills this in automatically.',
  noScoringRunCommand:
    'curl -X POST "http://localhost:8001/api/v1/admin/refresh?scope=scoring"',
  noScoringRunCommandHint: "Prefer the command line?",
  refreshAnalysis:
    "Starts a background scoring run: re-syncs prices and fundamentals, then recomputes every pillar score and the composite ranking. This takes several minutes for the full universe — the table updates when the run publishes. Model estimates, not advice.",
  pipeline:
    "Refresh all data downloads the company universe, prices, financial statements and news, then recomputes sentiment and scores. It can take a long time (tens of minutes). Several sources download at the same time, and results appear on the dashboard as soon as each source finishes — prices usually show first and scores follow, so numbers shown during a run are provisional until it completes. Pause and Stop take effect after the current batch finishes, not instantly; Resume continues where it paused, while Stop ends the run early. Items that fail are retried at the end. Model estimates, not advice.",
  pipelineProgressive:
    'You do not have to wait for the whole run: each source shows up on the Dashboard as soon as it has been downloaded. Prices (with the latest close and 1-day change) usually appear first; scores follow once the analysis has run, and until then a company shows "N/A — Not scored yet". Figures can still change while a run is in progress.',
  onboardingProgressive:
    "Data appears as soon as each source finishes — prices first, scores later — so you can start browsing while a refresh is still running.",
  unscoredNote: "Prices are in; scores appear as the analysis completes.",
  notScoredYet: "Not scored yet",
  priceChange:
    "Price is the latest close in the company's reporting currency; 1D is the change from the previous close (▲ up, ▼ down). Hover a value to see the price date. N/A means no price has been downloaded yet.",
  emptyRankingPage: "No companies on this page.",
  rankChange:
    "Change in rank versus the previous published scoring run. ▲ means the company moved up; ▼ means it moved down.",
  universeScope:
    "The core universe is every member of the S&P 500, Nasdaq-100, Euro Stoxx 50 and DAX (a few hundred companies) — fast to refresh and the default. Turn this on to analyse every screened US listing plus the European names (10,000+ companies); the first refresh then takes hours, and most small companies have thin data, so many will show N/A. Scores are model estimates, not advice. The choice applies to Refresh all data, scoring and the ML model.",
  mlPanel:
    "The ML pillar is a Random Forest model (the Milosevic 2016 method, modernised) that estimates, from past financial and price data, how likely a stock was to deliver a 1-year total return of at least 10% (an absolute return, not measured against the market). It is trained on monthly point-in-time snapshots since 2010: at each month-end it only sees filings that were already published by then, and only the stocks that were S&P 500 members on that date. It is validated walk-forward — trained on earlier years, tested on a later year, with a 12-month gap so no future data leaks in. You can skip Initialize: the ML pillar then shows N/A and the other pillars still work. Model estimates, not advice.",
  mlEmptyState:
    "Initialize downloads the model's training history (monthly prices since listing, stock splits and SEC filings as first published), trains the model, and shows how well it predicted past years. You can skip this step — the ML pillar then simply shows N/A and the ranking uses the other pillars.",
  mlAuc:
    "AUC measures how well the model ranked stocks against each other: it is computed within each month (did the stocks that went on to return ≥ 10% get higher model scores than those that did not?) and averaged over the test years the model had not seen. 0.5 is a coin flip and 1.0 would be perfect. Values around 0.53–0.57 are typical for honest stock-return models — a small historical edge, not a reliable forecast. Past accuracy does not guarantee future results.",
  mlQualityGate:
    "The quality gate is the set of checks the model must pass before it is used in the ranking by default: a mean AUC of at least 0.53, better than a coin flip (AUC above 0.5) in at least 70% of test years, and its top-10% picks beating its bottom-10% picks on average. If any check fails, its historical signal is considered too weak or too inconsistent to trust, so it is switched off unless you choose to override it. N/A means an older model report did not record that check.",
  mlYearChart:
    "One bar per test year: the model was trained only on earlier years (with a 12-month gap) and then scored on each month of that year; the bar is the average within-month AUC. Bars above the quality-gate line did well; bars near the coin-flip line (0.5) were no better than guessing. Hover a bar to also see that year's top-vs-bottom 10% return spread. N/A means that year had only winners or only losers, so AUC cannot be computed. Historical results, not a forecast.",
  mlWinShare:
    "The share of test years in which the model ranked stocks better than a coin flip (AUC above 0.5). A model with a decent average can still owe it to one lucky year; requiring at least 70% of years keeps only models whose small edge was historically consistent. Past consistency does not guarantee future results.",
  mlSpread:
    "Each month, the stocks the model scored highest (top 10%) and lowest (bottom 10%) are compared by their actual 1-year return; the spread is top minus bottom, averaged over the test years. A positive spread means the model's favourites historically did better than its least-favoured stocks; a negative one means they did worse. Historical, before costs, and not a prediction.",
  mlFeatureImportance:
    "The ten inputs the model relied on most, as a share of its decisions. A high share means the model used that input a lot, not that it causes a stock to rise. Importances describe the past fit, not future behaviour.",
  mlUseModel:
    "Turn this on to include the ML pillar in each stock's composite score. When it is off, the pillar shows N/A and the other pillars are re-weighted. If the model is below the quality gate you can still choose to use it, but its historical edge was weak. Model estimates, not advice.",
  priceChart:
    "The line shows the adjusted close price (splits and dividends handled). Ranges from 1 month up to 5 and 10 years are available; long ranges are thinned for display. A table of the most recent data points follows the chart for screen readers.",
  priceChartCompany:
    "The line shows the adjusted close — prices are adjusted for splits and dividends, so long-range returns are comparable. SMA50/SMA200 are 50- and 200-day moving averages of that close. Choose 1M to 10Y; 5Y and 10Y load the longer history on demand and are thinned for display. Toggle the sentiment overlay to see daily news sentiment on the same timeline.",
  priceHistoryPartial: "Showing the {span} of history available so far",
  priceTableCapped:
    "Table shows the most recent {count} trading days of the selected range.",
  csvExport:
    "Downloads exactly what you see: the current filters, sort order, and visible columns.",
  sentimentChart:
    "The line shows the daily mean document sentiment (−1 negative to +1 positive) from FinBERT; the bars show how many articles were published that day. Click a day to filter the news feed below. Model estimates, not advice.",
  sentimentScore:
    "Document sentiment from FinBERT: P(positive) − P(negative), from −1 (very negative) to +1 (very positive). 🟢 above +0.15, ⚪ between, 🔴 below −0.15. Model estimates, not advice.",
  aspectChips:
    "Aspects are the news topics the model detected (Earnings, Guidance, Litigation/Regulatory, …). Each chip's polarity follows the headline's sentiment.",
  fundamentalsGrid:
    "Each metric is shown against the median of same-sector companies: ▲ means the company is above the sector median, ▼ below, ● at it. For valuation multiples lower is usually better; for yields higher is better. N/A means the data source did not provide the metric.",
  financials:
    "Annual figures from SEC 10-K filings, in the company's reporting currency. Margins are shares of revenue; ROE is net income ÷ shareholders' equity. Historical, not a forecast.",
  intrinsicValue:
    "Graham's revised formula V = EPS × (8.5 + 2g) × 4.4 / Y estimates intrinsic value from trailing earnings, capped growth (−5% to +15%), and the AAA bond yield. The margin of safety is (V − price) / V: positive means the model estimates the price is below intrinsic value. A rule-of-thumb estimate, not advice.",
  scoreBreakdown:
    "Each pillar shows its normalized 0–100 score, its weight in the composite, and the raw inputs behind it. Expand a pillar to see exactly which numbers produced the score — nothing is hidden.",
  analystDistribution:
    "How covering analysts rate the stock, from strong buy to strong sell. The mean target is the average price target; low/high show the range. Fewer than 5 analysts is flagged as low coverage.",
  insiderSummary:
    "Net shares bought minus sold by company insiders (officers and directors) over the last six months, from regulatory filings. Insider selling has many benign reasons (diversification, taxes); treat this as context, not a signal.",
  peers:
    "Companies in the same sector with their latest composite scores. Same-sector comparison controls for industry-wide effects — a 60 in a strong sector means something different than a 60 in a weak one.",
  modelVotes:
    "Each ML model estimates the probability the stock returns ≥10% over one year. When the models disagree (probabilities more than 0.2 apart) the disagreement is shown, never averaged away. Model estimates, not advice.",
  analysisTabs:
    "Short-term lists upcoming earnings events and the current news-sentiment state. Long-term shows the ML model votes and the composite score. All numbers are model estimates based on historical data — not predictions or advice.",
  portfolioWizard:
    "The optimizer picks N names from the scored pool to maximize expected return minus risk aversion × half the variance, subject to your caps. The per-name cap limits any single position; the sector cap limits industry concentration; the liquidity floor excludes names that trade too little to build a position. Model estimates, not advice.",
  portfolioMetrics:
    "Expected return and volatility are annualized model estimates (the return blends recent history with the score-implied anchor). The Sharpe ratio is (expected return − 4% risk-free rate) / volatility. Effective positions (1/HHI of the weights) expresses concentration in plain terms: 8.0 means the portfolio behaves like 8 equal positions.",
  allocationTable:
    "Each row is one holding: its weight in the portfolio, its sector, and its share of total portfolio risk. A share of risk above the weight means the position contributes more risk than its size suggests (concentration); a negative share means the position historically reduces portfolio risk (a diversifier). Model estimates, not advice.",
  frontierChart:
    "Three reference points on the efficient frontier (the best expected return for each level of volatility): Min vol is the lowest-risk mix, Max Sharpe the best return per unit of risk, and Your portfolio the optimizer's pick for your risk aversion. Only these three points are computed — no curve is drawn between them. Hover a marker for its top holdings. Historical estimates, not predictions.",
  correlationHeatmap:
    "How the holdings' returns move together, from −1 (opposite) to +1 (identical). Lower correlations between holdings mean better diversification. Based on the last year of daily returns; correlations change over time.",
  pillarRadar:
    "Each axis is one of the six scoring pillars (0–100). The shape shows where each company is strong or weak relative to the others — a balanced polygon means consistent pillars, a spike means one standout pillar. Model estimates, not advice.",
} as const;
