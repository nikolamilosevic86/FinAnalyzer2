# User Guide

← [Documentation index](index.md) · Related: [Glossary](glossary.md) · [Ranking methodology](methodology.md)

This guide explains how to use FinAnalyzer 2: what each screen shows, how to read the numbers, and what to do when something is missing. The same explanations are available inside the app via the "How to read this" info icons on every score, chart, and metric.

## 1. Getting started (5 steps)

1. **Open the dashboard** — the ranked list of companies loads, sorted by composite score (highest first).
2. **Pick a universe** — S&P 500 (default), Nasdaq-100, Europe (Euro Stoxx 50 + DAX), All, or your Watchlist. The switch **Analyse the full universe** above the refresh button decides how many companies are downloaded and scored: ~590 index members by default, or every listed company (10,000+, hours) when on.
3. **Scan and filter** — filter by sector, industry, market cap, or minimum score; sort any column.
4. **Open a company** — click any row for the full company dashboard.
5. **Build a portfolio** — from the dashboard header, run the Portfolio Builder wizard.

## 2. Main dashboard (ranked list)

The dashboard is a ranked table of companies. Each row shows:

- **Rank** — position in the current universe by composite score.
- **★ watchlist toggle** — one click adds/removes the company from your watchlist (stored in your browser; no account needed).
- **Ticker, company name, sector** — identification columns.
- **Score** — the 0–100 composite score with a letter grade (A ≥ 80, B ≥ 65, C ≥ 50, D ≥ 35, E < 35) and a colored bar.
- **Confidence badge** (`6/6` or `4/6`) — how many of the six pillars could be scored. Hover lists which pillars are missing and why.
- **Pillar mini-bars** (row expand) — the six pillar scores with a one-line "top reason".

**How to read the score:** it is a weighted blend of six pillars — ML (25%), Quality (22%), Graham intrinsic value (16%), Value (12%), Sentiment (13%), Analysts (12%). It is a *relative* ranking within the selected universe, not an absolute verdict. See [Ranking methodology](methodology.md) for every pillar's inputs.

**Universe selector:** `S&P 500` (default), `All US (~3,000)`, `Europe (Euro Stoxx 50 + DAX, ~90)`, `All tracked (~3,100)`, `Watchlist`.

**Freshness banner:** per-domain "as of" dates with domain-specific staleness thresholds — prices > 1 trading day, news > 24 h, analyst data > 7 days, fundamentals > 7 days, statements > 100 days (quarterly cycle) — flagged amber; > 2× threshold flagged red.

**Refresh all data:** the button above the table fetches the freshest prices, financial statements, news and sentiment for every tracked company and recomputes the ranking — on a fresh install it fills everything from scratch. It runs in the background (typically tens of minutes), so you can keep browsing; the table updates by itself as results arrive, and the first ranking usually appears long before the run ends. **Pause** holds the run after the current batch and **Resume** continues; **Stop** ends it and keeps everything already loaded. While a run is in progress the ranking is provisional — it is final when the status reads "Completed". Failed individual companies are counted per stage and never block the rest.

## 3. Company dashboard

Clicking any row opens the company page. Sections, top to bottom:

1. **Header** — price, 1-day change, 52-week range, market cap, composite score with grade and rank change vs. the previous run, volatility band.
2. **Price chart** — 1Y daily candles with SMA50/SMA200 moving averages and an optional sentiment overlay. Crosshair tooltip, zoom/pan, range toggles.
3. **Fundamentals** — valuation multiples (P/E, fwd P/E, P/B, P/S), EPS and growth, dividend yield and payout, profitability (ROE, ROA, margins), balance-sheet health (D/E, current ratio, FCF), revenue and growth.
4. **Intrinsic value (Graham)** — estimated intrinsic value V, current price, and **margin of safety** (positive = potentially cheap, negative = trading above estimated value). The exact inputs (EPS, growth g, bond yield Y) are shown so you can audit the arithmetic. See [methodology §7](methodology.md#7-pillar-6--intrinsic-value-benjamin-grahams-revised-formula).
5. **Score breakdown** (expandable) — each pillar's raw inputs: e.g., F-Score = 7/9 with the 9 criteria listed; RF probability = 0.81; sentiment = +0.34 with aspect breakdown.
6. **News feed** — color-coded sentiment per article (always paired with a label/number, never color alone), with per-aspect sentiment (Earnings, Guidance, Product, Litigation/Regulatory, M&A, Management, Macro, Supply chain, Analyst action).
7. **Sentiment time chart** — daily mean sentiment with article counts; click a day to filter the news feed to that date.
8. **Analyst ratings** — consensus, rating distribution, 12-month price targets vs. current price (implied upside), analyst count.
9. **Executives** — officers and insider-transaction summary.
10. **Peers** — peer companies with their composite scores for relative standing.
11. **Analysis** — short-term (1–3 months) and long-term (12 months) written analysis, rule-based from the structured data (optionally AI-polished, always labeled).

**What the models said:** the ML pillar shows the Random Forest's probability, label and top SHAP contributions. The pillar can show several models side by side with their disagreement, but v1 ships one model (a gradient-boosted challenger was tested and gave no reliable gain, see [ML pipeline](ml-pipeline.md)).

## 4. Watchlist

Tap ★ on any dashboard row to add a company. The watchlist:

- Persists in your browser's localStorage (no account needed).
- Is available as a universe in the ranking (`/?universe=watchlist`) and in the Portfolio Builder — it doubles as your portfolio candidate list.

## 5. Compare view

Select 2–4 tickers via the compare checkboxes on the dashboard (or "Compare with…" on a company page):

- **Rows are metrics, columns are tickers** — composite score + grade, six pillar scores, intrinsic value + margin of safety, valuation multiples, profitability, growth, risk band, dividend yield, analyst consensus + implied upside, 1Y price change.
- **Best-in-row highlighting** — the leading value per metric row is emphasized.
- **Delta column** — each ticker's value vs. the group median, so "is 38 P/E expensive?" is answered relative to the actual comparison set.
- **Radar chart** — normalized six-pillar shape comparison.
- Companies are compared in their **reporting currencies** (US names USD, European names EUR etc.); currency is labeled per column.

## 6. Portfolio Builder

A guided wizard that turns the ranked universe into a diversified portfolio using Modern Portfolio Theory (Markowitz mean-variance optimization), with every number explained.

### Wizard parameters

| Parameter | Options | Default | Notes |
|---|---|---|---|
| Number of stocks (N) | 5–50 | 15 | Hard cap 50: covariance estimation degrades beyond ~50 assets on 3y of daily data |
| Risk profile | Conservative / Balanced / Growth / Aggressive | Balanced | Maps to risk-aversion γ and target volatility (table below) |
| Universe | S&P 500 / All US / Europe / All tracked / Watchlist | S&P 500 | Candidate pool filtered further by data-quality gates |
| Max weight per stock | 5–25% | 10% | Concentration guard |
| Min weight per stock | 0–2% | 1% | Positions below are dropped and weights re-normalized |
| Sector cap | 0–50% per sector | 35% | Prevents single-sector pile-up |
| Excluded sectors | multi-select | none | e.g., exclude Tobacco, Firearms |
| Min composite score | 0–100 | 60 | Only ranked-eligible names enter the optimizer |
| Min market cap / liquidity | presets | $10B / $5M ADV | Ensures tradability; ADV converted to USD at the daily rate for European names |
| Investment amount | free number | optional | If set, weights are converted to share counts at last close |

### Risk profiles

| Profile | Risk aversion γ | Target vol (ann.) | Behavior |
|---|---|---|---|
| Conservative | 8 | ~10% | Tilts toward min-variance; quality/dividend names |
| Balanced | 4 | ~15% | Near the max-Sharpe region |
| Growth | 2 | ~20% | Accepts more volatility for return |
| Aggressive | 1 | unconstrained | Max-Sharpe with looser caps |

### How the optimizer works

1. **Candidate pool** — tickers passing data-quality gates: ≥ 3 years of daily prices, complete composite score, liquidity floor.
2. **Expected returns μ** — raw historical mean returns are too noisy to optimize on. v1 blends two signals 50/50: the historical annualized return shrunk halfway toward the candidates' average (so last year's big winners don't dominate) and a **score-implied return** (composite score mapped to forward return via the walk-forward backtest's score→return relationship).
3. **Covariance Σ** — daily returns over 3 years with **Ledoit–Wolf shrinkage** toward a constant-correlation target; the raw sample covariance is singular/noisy at this N.
4. **Optimization** (long-only convex QP):

```
maximize    μᵀw − (γ/2)·wᵀΣw
subject to  Σ wᵢ = 1
            w_min ≤ wᵢ ≤ w_max
            Σ_{i ∈ sector s} wᵢ ≤ sector_cap(s)
            wᵢ = 0 for excluded tickers
```

Solved with **scipy SLSQP**. The same run also computes three reference portfolios on the frontier — **Min Volatility**, **Max Sharpe**, and the **user's risk-profile portfolio** — all displayed so the user sees where their choice sits.

### Results view

- **Allocation table** — per-holding weight, shares (if an investment amount was set), sector, composite score, expected return, risk contribution.
- **Efficient frontier chart** — hover any point for that portfolio's top-5 holdings and vol/return; the three reference portfolios are distinct clickable markers.
- **Risk contribution chart** — how much of total portfolio volatility each position causes; reveals hidden concentration.
- **Correlation heatmap** — pairwise correlations; click a cell to highlight both tickers in the allocation table.
- **Sector donut** — sector weights; click a slice to filter the allocation table.
- **"Why this portfolio"** — a grounded explanation including the mandatory caveats block: expected returns are estimates, FX movements are not modeled for European names, and historical relationships may not persist.
- **Save / Export CSV** — save the portfolio (listed on the Portfolio landing page) or export holdings.

### Key metrics explained

- **Sharpe ratio** — (expected return − 4% risk-free rate) / volatility; risk-adjusted return.
- **Expected volatility** — annualized standard deviation of portfolio returns (estimate, based on 3y history).
- **Effective number of bets** — how many independent risk sources the portfolio really has (1/HHI of risk contributions).
- **Max drawdown** — largest historical peak-to-trough decline; the loss an investor would have felt buying the top and selling the bottom.

## 7. Help affordances

- **"How to read this"** — every score, chart, metric, and wizard parameter has an info icon with a 2–3 sentence plain-language explanation. All help copy lives in one central module so it stays consistent.
- **Onboarding callouts** — first run shows a 3-step guide (choose universe → scan the ranked list → build a portfolio) as dismissible cards inside the real UI.
- **Empty states** — every empty panel says what will appear here and how to get it ("No watchlist stocks yet — tap ★ on any row").
- **In-app Help page** — the nav's Help item contains this guide in condensed form.

## 8. Error handling & user transparency

Errors are honest, actionable, and never silent.

**Never rules:** never a blank section; never a raw stack trace or HTTP code with no explanation; never a dead end (every error offers a next action); never an error that silently hides data the user could still use.

| Class | Example | What you see |
|---|---|---|
| **Data unavailable** | No analyst coverage for a small-cap | Inline `N/A — reason` in the metric's place ("N/A — fewer than 5 analysts cover APLE"); rest of the page fully functional |
| **Provider outage** | Yahoo prices down, circuit breaker open | Amber panel banner: "Live price data is temporarily unavailable (source: Yahoo Finance). Showing last synced data from 21 Dec, 22:04 UTC." Data still renders, clearly dated; `[Retry]` button |
| **Partial scoring** | ML pillar missing for a 2024 listing | Confidence badge shows `5/6`; score breakdown lists the missing pillar with its reason; composite re-normalized and labeled as such |
| **Invalid input** | Compare with 5 tickers; portfolio N = 80 | Inline field-level message next to the control ("Compare up to 4 tickers — remove one"), never a modal; the control keeps your input for editing |
| **Section failure** | One API call fails while others succeed | Only that panel shows an error card: "Couldn't load analyst ratings. [Retry]" — siblings render normally |
| **Page failure** | Company endpoint 500s | Page-level fallback with the ticker still visible, `[Retry]` and `[Back to dashboard]`; correlation ID shown for support |
| **Action failure** | Save portfolio fails | Toast: "Portfolio wasn't saved — the server didn't respond. [Retry]"; the wizard state is preserved so retry is one click |
| **Stale data** | Fundamentals older than threshold | Amber/red freshness flag — a warning, not an error; data stays usable |

Every error carries a **correlation ID** you can quote when reporting an issue — it pinpoints the exact server log line.

## 9. Design principles behind the UI

1. **Explain every number.** No score, ratio, or chart point appears without a way to see how it was computed.
2. **Show disagreement, not false certainty.** When models disagree, both votes are shown with confidence.
3. **Label estimates as estimates.** Expected returns, sentiment, and model probabilities name the estimation method and its window.
4. **Freshness is always visible.** Every data panel shows its "as of" date; staleness is flagged, never hidden.
5. **Never color-only.** Sentiment and grades pair color with a label, number, or icon.
6. **Progressive disclosure.** Ranked list → row expand → company page → score breakdown → raw inputs.
7. **Data gaps are stated, not papered over.** A missing metric renders as "N/A — reason", never as a fabricated zero.

## 10. Related documents

- [Glossary](glossary.md) — every financial term used above
- [Ranking methodology](methodology.md) — how the scores are computed
- [Operations](operations.md) — how to run the app
