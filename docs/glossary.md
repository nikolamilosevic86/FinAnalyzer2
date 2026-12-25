# Glossary & References

← [Documentation index](index.md)

## 1. Glossary

- **ABSA** — Aspect-Based Sentiment Analysis: sentiment scored per aspect (e.g., "Litigation") within a document, not just overall.
- **Composite score** — weighted 0–100 aggregate of the six pillars.
- **Graham intrinsic value (V)** — Benjamin Graham's revised formula: V = [EPS × (8.5 + 2g) × 4.4] / Y; an absolute-valuation estimate anchored to AAA bond yields.
- **Margin of safety (MoS)** — (V − price) / V; how much cheaper the stock trades than its estimated intrinsic value. Positive = potential bargain; negative = trading above estimated intrinsic value.
- **F-Score** — Piotroski 9-point fundamental strength score.
- **IC** — Information coefficient: correlation between predicted scores and realized forward returns.
- **Pillar** — one of the six scoring methods (ML, Value, Quality, Graham IV, Sentiment, Analysts).
- **Walk-forward CV** — time-ordered cross-validation that trains on the past and tests on the future, avoiding leakage.
- **MPT** — Modern Portfolio Theory (Markowitz 1952): portfolio return/risk from expected returns μ and covariance Σ; diversification reduces risk not perfectly correlated.
- **Efficient frontier** — the set of portfolios with the highest expected return for each volatility level; the Portfolio Builder plots Min-Vol, Max-Sharpe, and the user's chosen point on it.
- **Sharpe ratio** — (expected return − risk-free rate) / volatility; risk-adjusted return.
- **Ledoit–Wolf shrinkage** — regularized covariance estimate pulling the sample covariance toward a structured target, stabilizing the optimizer.
- **Effective number of bets** — 1/HHI of risk contributions; how many independent risk sources the portfolio really has.
- **Risk contribution (marginal)** — how much of total portfolio volatility each position causes (weight × covariance with the rest); reveals hidden concentration.
- **Max drawdown** — largest peak-to-trough decline over a window; the loss an investor would have felt buying the top and selling the bottom.
- **Within-month AUC** — the ML model's ranking quality measured among stocks on the same date, then averaged over months. 0.5 is a coin flip and 1.0 is perfect. Honest one-year stock models usually land around 0.52–0.57.
- **Embargo (12-month)** — the gap between the newest training row and the test year, so that training labels (which look 12 months ahead) never overlap the test period.
- **Point-in-time** — using only information that was public at the date in question: filings already published, prices up to that day, index membership on that day.
- **Survivorship bias** — the optimistic distortion from studying only companies that are still around (or still in an index) today.
- **Decile spread (top-minus-bottom)** — the average 1-year return of the model's top 10% of stocks minus its bottom 10%.

## 2. References

1. Milosevic, N. (2016). *Equity forecast: Predicting long term stock price movement using machine learning.* arXiv:1603.00751. Journal of Economics Library 3(2), 288–294.
2. Original FinAnalyzer implementation (Java): https://github.com/nikolamilosevic86/FinAnalyzer — 8-indicator Random Forest ("Buy" if ≥10% growth predicted over 1 year, ~71% reported in tool), Yahoo Finance data + RSS news (now broken).
3. Piotroski, J. (2002). *Value Investing: The Use of Historical Financial Statement Information to Separate Winners from Losers.*
4. Graham, B. (1949; rev. 1962/1974). *The Intelligent Investor* — revised intrinsic-value formula V = [EPS × (8.5 + 2g) × 4.4] / Y.
5. Markowitz, H. (1952). *Portfolio Selection.* The Journal of Finance 7(1), 77–91 — foundation of the Portfolio Builder.
6. Ledoit, O. & Wolf, M. (2004). *A well-conditioned estimator for large-dimensional covariance matrices.*
7. Altman, E. (1968). *Financial Ratios, Discriminant Analysis and the Prediction of Corporate Bankruptcy.*
8. Fama, E. & French, K. (1993, 2015). *Common risk factors…* / *A five-factor asset pricing model.*
9. Jegadeesh, N. & Titman, S. (1993). *Returns to Buying Winners and Selling Losers.*
10. Novy-Marx, R. (2013). *The other side of value: The gross profitability premium.*
11. Blitz, D. & van Vliet, P. (2007). *The Volatility Effect.*
12. Arnott, Harvey, et al. (2019). *Alice's Adventures in Factorland* — factor-mining/crowding critique motivating our validation harness.
13. SEC EDGAR data APIs & fair-access policy: https://www.sec.gov/os/accessing-edgar-data (10 req/s, declared User-Agent, nightly bulk `companyfacts.zip` / `submissions.zip`).
14. Finnhub API documentation & free-tier limits: https://finnhub.io/docs/api (60 calls/min; per-endpoint free/premium coverage).
15. yfinance documentation & issue tracker: https://ranaroussi.github.io/yfinance/ (research/personal-use license; known broken endpoints tracked in [data sources](data-sources.md#4-known-broken--constrained-endpoints-as-of-2026-12-21)).
16. FRED (Federal Reserve Economic Data) API — AAA corporate bond yield series: https://fred.stlouisfed.org/docs/api/fred/ (free API key; input to the Graham pillar).

## 3. Disclaimer

The information produced by FinAnalyzer 2 does not constitute financial advice and is provided for general information and research purposes only. No warranty, express or implied, is given as to accuracy or completeness. The operators accept no liability for any loss or damage arising from use of the software or its outputs. Model outputs are probabilistic, may be wrong, and historical performance does not guarantee future results.

## 4. Related documents

- [User guide](user-guide.md) — the terms above in context
- [Methodology](methodology.md) — how the scored quantities are defined and computed
- [Decisions & risks](decisions.md) — project constraints and non-goals
