/**
 * Central help content (design §4.5): every user-visible explanation
 * lives here — never inline per-screen strings — so copy is reviewable
 * and consistent. Tone: numbers first, plain language, hedged claims.
 */
export const HELP = {
  score: "The composite score blends six pillars (0–100, higher = more attractive per the model). It is a model estimate, not advice — see the breakdown for each pillar's contribution.",
  confidence:
    "How many of the six pillars had data for this company. A partial set (e.g. 4/6) means the weights were re-normalized over the available pillars — the score is still comparable, but less certain.",
  riskBand:
    "Annualized volatility of the last year of daily returns: Low < 20%, Moderate 20–35%, High > 35%. Historical volatility is not a prediction of future risk.",
  dividendYield:
    "Trailing twelve-month dividends divided by the current price, in the company's reporting currency. N/A means the company pays no dividend or the data is unavailable.",
  rankChange:
    "Change in rank versus the previous published scoring run. ▲ means the company moved up; ▼ means it moved down.",
  priceChart:
    "The line shows the adjusted close price (splits and dividends handled). Full data points are available in the table below the chart for screen readers.",
  csvExport:
    "Downloads exactly what you see: the current filters, sort order, and visible columns.",
  sentimentChart:
    "The line shows the daily mean document sentiment (−1 negative to +1 positive) from FinBERT; the bars show how many articles were published that day. Click a day to filter the news feed below. Model estimates, not advice.",
  sentimentScore:
    "Document sentiment from FinBERT: P(positive) − P(negative), from −1 (very negative) to +1 (very positive). 🟢 above +0.15, ⚪ between, 🔴 below −0.15. Model estimates, not advice.",
  aspectChips:
    "Aspects are the news topics the model detected (Earnings, Guidance, Litigation/Regulatory, …). Each chip's polarity follows the headline's sentiment.",
} as const;
