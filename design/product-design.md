# FinAnalyzer 2 — Product Design Document

**Version:** 1.8 · **Date:** 2026-12-22 · **Status:** Ready for implementation — decisions locked
*(v1.8 — final review: provider interface aligned to the 11 data domains; `/universe` gains a `tickers=` filter (watchlist) and `index=europe`; `GET /portfolio` list endpoint added; company-page section numbering unified; "Add to portfolio candidates" concretized as watchlist integration; dedup embedding model named; `/healthz` added to the API surface.*
*(v1.6 — added Pillar 6: intrinsic value via Benjamin Graham's revised formula (V = [EPS × (8.5 + 2g) × 4.4] / Y) with margin of safety; composite re-weighted to six pillars (§6.6–6.8); FRED AAA bond yield added as a data domain; Graham margin of safety added to the ML feature set; company/compare UI updated.
v1.5 — product decisions applied: free-tier data only; rule-based narratives with optional free NVIDIA NIM; no auth in v1; universe extended to European large caps (Euro Stoxx 50 + DAX) with currency handling (§5.1.5); 1-year news backfill; CLI-only backtests; default risk profiles; Podman deployment. §11 converted to a decisions log.
v1.4 — final consistency pass: scheduler decision unified, routes completed, Peers added as a data domain.
v1.3 — senior design review: design principles (§3.1), app shell & navigation (§4.6), risk/yield columns + score-confidence badges (§4.2), peers & data-gap handling (§4.3), portfolio edge cases (§4.4), Compare view (F17), UX success metrics (§2.3).
v1.2 — MPT Portfolio Builder view (§4.4, F16, G8); HeroUI mandated as the design system (§4.5, §7.3).
v1.1 — data-source stability review with verified free-tier limits (§5.1.1–5.1.4).)*
**Author:** Product/Engineering
**Implementation plan:** [`docs/implementation-plan.md`](../docs/implementation-plan.md) — phased, trackable tasks derived from §9
**Related work:** Milosevic, N. *"Equity forecast: Predicting long term stock price movement using machine learning."* arXiv:1603.00751 (2016); original FinAnalyzer (Java, GitHub: `nikolamilosevic86/FinAnalyzer`)

---

## 1. Executive Summary

FinAnalyzer 2 is a web application that helps a long-term investor (1-year horizon) decide **which companies are worth investing in**. It ingests fundamental data, market prices, corporate news, analyst estimates, and executive information for the **S&P 500 (default view), up to ~3,000 US-listed companies, and European large caps (Euro Stoxx 50 + DAX)**, runs a set of complementary analysis methods on each company, aggregates them into a single **0–100 composite score**, and presents the results as a **ranked dashboard**.

Clicking any company opens a **company dashboard** with fundamentals, price chart, executives, color-coded news with sentiment, a news-sentiment time series, analyst ratings and price targets, **Graham intrinsic value with margin of safety**, and a written **short-term and long-term analysis** that explains what each scoring model concluded and why.

A **Portfolio Builder** (§4.4) then turns the ranked universe into an actual diversified portfolio using Modern Portfolio Theory — parameterized by stock count, risk profile and constraints — and explains every number in the result.

The system is a rewrite of the original FinAnalyzer desktop tool (Java/Swing, Yahoo Finance API — now broken) as a modern stack: **React frontend + Python backend**, with pluggable data providers so no single vendor outage breaks the app.

> **Disclaimer (must appear in-product):** FinAnalyzer 2 is an information and research tool. It does not constitute financial advice, and no warranty is given as to accuracy or completeness. Users are responsible for their own investment decisions.

---

## 2. Goals, Non-Goals, and Success Metrics

### 2.1 Goals

| # | Goal |
|---|------|
| G1 | Rank ~3,100 US and European listed companies (Nasdaq/NYSE/AMEX screen + Euro Stoxx 50 + DAX) by attractiveness as a **1-year-horizon long-term investment**. |
| G2 | Reproduce the **arXiv:1603.00751 method** (Random Forest on 8 indicators, predicting ≥10% price growth over 1 year) as one scoring pillar, retrained on modern data. |
| G3 | Add complementary methods: fundamental quality/value scoring (Piotroski F-Score, Altman Z-Score, factor scores), **absolute valuation via Benjamin Graham's revised intrinsic-value formula (margin of safety)**, **news sentiment + aspect-based sentiment analysis (ABSA)**, analyst consensus, and a rule-based narrative analysis (optional free-LLM polish, §7.4). |
| G4 | Aggregate all methods into one transparent, explainable composite score with per-pillar drill-down. |
| G5 | Provide a company dashboard: fundamentals, ticker/price, executives, sentiment-colored news feed, sentiment time chart, analyst ratings/targets, and short/long-term written analysis. |
| G6 | Be resilient to data-provider outages (Yahoo Finance is explicitly unreliable) via a provider-abstraction layer and caching. |
| G7 | Keep the composite score **explainable** — every score must be decomposable into its inputs. |
| G8 | Provide an MPT-based **Portfolio Builder** that constructs a diversified portfolio from the ranked universe, parameterized by stock count, risk profile and constraints, with a full explanation of the result (§4.4). |

### 2.2 Non-Goals (v1)

- Intraday/real-time trading signals, order execution, brokerage integration, or automated rebalancing. (Portfolio *construction* via Modern Portfolio Theory is in scope — F16/§4.4 — but the app never places trades.)
- Options, fixed income, or crypto. (FX *conversion for display* is in scope for European names — §5.1.5; FX trading is not.)
- Backtesting UI — the backtest harness is CLI-only, permanently for v1 (decision 2026-12-21).
- Multi-user accounts, entitlements, authentication, or payment — single-user, localhost-bound deployment in v1 (§7.5).
- Hosted LLM services (OpenAI/Azure/Anthropic) — narratives are rule-based by default; the only optional LLM is a free NVIDIA NIM endpoint (§7.4).
- Tax or regulatory reporting.

### 2.3 Success Metrics

| Metric | Target |
|--------|--------|
| Universe coverage | ≥ 95% of S&P 500 and ≥ 90% of European names (Euro Stoxx 50 + DAX) with complete pillar scores after a full refresh |
| Full-universe refresh time | ≤ 4 h for ~3,100 tickers on the free-tier provider stack — no paid provider in v1 (rate-limit math in §5.1.1) |
| Dashboard p95 latency | ≤ 2 s for ranked list (cached), ≤ 5 s cold |
| Company page p95 latency | ≤ 1.5 s (cached) |
| Model validation | Milosevic-style classifier passes the **realistic quality gate** on out-of-sample walk-forward tests with a 12-month embargo: mean within-month AUC ≥ 0.53, AUC above 0.5 in ≥ 70% of test years, positive top-vs-bottom decile spread (decision 18, docs/decisions.md; the original ≥ 0.65 target is not reachable without look-ahead or survivorship leakage, and the paper's 76.5% accuracy came from random splits) |
| Sentiment pipeline | ≥ 90% of scored news items have both document sentiment and ≥ 1 aspect score |
| Time-to-first-insight (UX) | A new user reaches a company dashboard in ≤ 3 clicks / 60 s from app open |
| Explanation coverage (UX) | 100% of scores and charts render a "How to read this" help affordance |
| Portfolio task success (UX) | ≥ 8/10 first-time usability-test users complete the portfolio wizard unaided |
| Test coverage | ≥ 70% line coverage on backend and frontend, CI-enforced on every PR (gate configured in implementation plan P0.1) |

---

## 3. Users and Use Cases

### 3.1 Design principles

These principles govern every screen; when a design decision is ambiguous, the principle wins.

1. **Explain every number.** No score, ratio, or chart point appears without a way to see how it was computed ("How to read this" affordance everywhere).
2. **Show disagreement, not false certainty.** When models disagree, the UI shows both votes with confidence — never a single confident-sounding answer.
3. **Label estimates as estimates.** Expected returns, sentiment, and model probabilities are estimates; the UI names the estimation method and its window.
4. **Freshness is always visible.** Every data panel shows its "as of" date; staleness is flagged, never hidden.
5. **Never color-only.** Sentiment and grades pair color with a label, number, or icon (accessibility + glanceability).
6. **Progressive disclosure.** Ranked list → row expand → company page → score breakdown → raw inputs: detail deepens as the user asks for it; the first screen stays scannable.
7. **Data gaps are stated, not papered over.** A missing metric renders as "N/A — reason", never as a fabricated zero or neutral value.

### 3.2 Personas

- **P1 — Long-term retail investor (primary).** Wants a shortlist of companies to research further. Reads the ranked list, filters by sector, opens top candidates' dashboards.
- **P2 — Quant-curious analyst.** Wants to see *why* a company ranks where it does: pillar scores, factor values, model probabilities, sentiment trends.
- **P3 — Portfolio hobbyist / author of the original tool.** Wants the paper's method preserved and modernized, plus news sentiment added.

### 3.3 Key User Journeys

**J1 — Weekly shortlist.** Open dashboard → ranked table loads (cached) → sort/filter by sector, market cap, composite score → open top 5 companies → read long-term analysis → note candidates.

**J2 — Deep dive on one company.** Search ticker → company dashboard → scan fundamentals and price chart → skim color-coded news → check sentiment trend chart → read "what the models said" → check analyst consensus and price target vs. current price → decide.

**J3 — Method transparency.** On company page, expand "Score breakdown" → see each pillar's raw inputs (e.g., F-Score = 7/9 with the 9 criteria listed; RF probability = 0.81; sentiment = +0.34 with aspect breakdown) → trust or discount the ranking.

**J4 — Data refresh.** System runs scheduled ingestion → new prices, fundamentals, news, analyst data land in DB → scores recomputed → dashboard shows "Last updated" timestamp and per-pillar freshness.

**J5 — Build a portfolio.** Click "Build portfolio" → wizard: 15 stocks, Balanced risk profile, sector cap 35% → optimizer runs → review allocation, position on the efficient frontier, and per-stock risk contributions → read "Why this portfolio" → save or export CSV.

---

## 4. Product Scope & Feature Specification

### 4.1 Feature List

| ID | Feature | Priority |
|----|---------|----------|
| F1 | Ranked dashboard of companies (S&P 500 default; ~3,100 US + European tickers selectable) | P0 |
| F2 | Composite score (0–100) + per-pillar scores, sortable/filterable table | P0 |
| F3 | Company dashboard: fundamentals, price chart, ticker info | P0 |
| F4 | News feed with document sentiment + aspect-based sentiment, color-coded | P0 |
| F5 | News sentiment time-series chart (daily/weekly aggregate) | P0 |
| F6 | Executives (insider/officer) information panel | P1 |
| F7 | Analyst ratings (consensus, distribution) and 12-month price targets | P0 |
| F8 | Short-term (1–3 months) and long-term (12 months) written analysis | P0 |
| F9 | "What the models said" panel: per-model outputs with confidence | P0 |
| F10 | Score breakdown / explainability panel | P0 |
| F11 | Search & filters (sector, industry, market cap, score range, name/ticker) | P0 |
| F12 | Watchlist (persisted in browser localStorage — v1 has no auth/backend user store; ★ toggle in ranked list; usable as a universe in ranking and portfolio builder via the ranking API's explicit ticker-list filter) | P1 |
| F13 | Data freshness indicators & manual "refresh" trigger | P1 |
| F14 | Export ranked list to CSV | P2 |
| F15 | Narrative generation — rule-based (deterministic, from structured data) by default; optional LLM enhancement via a free NVIDIA NIM endpoint behind a feature flag; disclaimer always | P1 |
| F16 | Portfolio Builder: MPT optimization with parameters (stock count, risk profile, constraints), efficient frontier, risk decomposition, and grounded explanation | P1 |
| F17 | Compare view: side-by-side fundamentals, pillar scores, risk and valuation for 2–4 tickers | P1 |
| F18 | Intrinsic value via Benjamin Graham's revised formula (V and margin of safety) — shown on company/compare pages and included as a scoring pillar | P0 |

### 4.2 Main Dashboard (Ranked List)

**Layout**

```
┌────────────────────────────────────────────────────────────────────────────┐
│  FinAnalyzer 2        [Search ticker/company…]        Universe: S&P 500 ▾  │
│                       Last full refresh: 2026-12-21 06:00 UTC   [Refresh]  │
├────────────────────────────────────────────────────────────────────────────┤
│ Filters: [Sector ▾] [Industry ▾] [Market cap ▾] [Score ≥ __] [Risk ▾] [Pillar ▾] │
├────────────────────────────────────────────────────────────────────────────┤
│ Rank │ ★ │ Ticker │ Company     │ Sector     │ Price  │ 1Y chg │ Risk │ Yld  │ Score    │
│      │   │        │             │            │        │        │ band │      │          │
│  1   │ ☆ │ NVDA   │ NVIDIA Corp │ Technology │ 178.42 │ +34%   │ High │ 0.0% │ 87 A 6/6 │
│  2   │ ★ │ MSFT   │ Microsoft   │ Technology │ 512.10 │ +18%   │ Mod  │ 0.7% │ 84 A 6/6 │
│  …                                                                        │
├────────────────────────────────────────────────────────────────────────────┤
│ Row expand: mini pillar bars (ML ▮▮▮▮▮  Value ▮▮▮▮  Quality ▮▮▮▮▮          │
│              Sentiment ▮▮▮  Analysts ▮▮▮▮  Graham ▮▮)  + [Open dashboard →] │
└────────────────────────────────────────────────────────────────────────────┘
```

**Behavior**

- Default sort: composite score descending. Columns sortable; sticky header; virtualized rows (~3,100 rows must scroll smoothly).
- Score cell: numeric 0–100 + letter grade (A ≥ 80, B ≥ 65, C ≥ 50, D ≥ 35, E < 35) + colored bar + **confidence badge** (`6/6` = all pillars scored; `4/6` = partial coverage — hover lists which pillars are missing and why).
- **Risk band** column: annualized 1y volatility bucketed Low < 20% / Moderate 20–35% / High > 35%, as a chip with the exact number on hover. A ranking of "attractiveness" without visible risk invites over-concentration in volatile names — risk must be on the first screen, not buried in the company page.
- **Dividend yield** column: sortable; investors commonly screen on it and the data is already ingested.
- **★ watchlist toggle** in every row — one click, no page navigation.
- **"How to read this" popover** on the Score column header: the six pillars, default weights, and grade bands in 3 sentences (design principle 1).
- Row expansion shows the six pillar mini-bars and a one-line "top reason" (e.g., "Strong quality (F-Score 8/9) and positive news sentiment trend").
- Clicking a row navigates to the company dashboard.
- Universe selector: `S&P 500` (default), `All US (~3,000)`, `Europe (Euro Stoxx 50 + DAX, ~90)`, `All tracked (~3,100)`, `Watchlist`.
- Freshness banner: per-domain "as of" dates with domain-specific staleness thresholds — prices > 1 trading day, news > 24 h, analyst data > 7 days, fundamentals > 7 days, statements > 100 days (quarterly cycle) — flagged amber; > 2× threshold flagged red.
- **Saved filter presets** (e.g., "Quality ≥ 80 & yield > 2") stored **in the URL query params only** (shareable/bookmarkable; v1 has no backend user store — same rationale as the localStorage watchlist, F12).
- **Compare selection**: checkbox per row → floating action bar "Compare (2)" → opens the Compare view (F17).

### 4.3 Company Dashboard

**Layout (single page, sections stacked)**

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ ← Back   NVDA — NVIDIA Corporation   NASDAQ · Technology / Semiconductors    │
│ Price: $178.42  ▲ +1.2% (1D)   52w: 89.40–195.10   Mkt cap: $4.35T           │
│ Composite score: 87 (A) ▲2 vs last run · Vol band: High   [Score breakdown ▾]  │
├──────────────────────┬───────────────────────────────────────────────────────┤
│ 1. Price chart       │ 2. Fundamentals                                       │
│    1Y daily candles  │  P/E 38.2 · Fwd P/E 29.1 · P/B 41.3 · P/S 26.8        │
│    + SMA50/SMA200    │  EPS (ttm) 4.67 · EPS growth +41% YoY                 │
│    + sentiment       │  Div yield 0.03% · Payout 1.2% · Beta 1.71            │
│    overlay toggle    │  ROE 91% · ROA 55% · Gross margin 75% · Op margin 62% │
│                      │  D/E 0.23 · Current ratio 4.2 · FCF $60.8B            │
│                      │  Revenue (ttm) $162B · Rev growth +62% YoY            │
├──────────────────────┴───────────────────────────────────────────────────────┤
│ 3. Intrinsic value (Graham)                                                  │
│    V = $96.40 · Price $178.42 · MoS −46% 🔴 OVERVALUED                       │
│    inputs: EPS 4.67 · g capped 15% · Y (AAA) 5.2%   [How to read] [detail ▾] │
├──────────────────────────────────────────────────────────────────────────────┤
│ 4. Score breakdown (expandable)                                              │
│    ML (Milosevic RF):  P(up ≥10% in 1y) = 0.81  → 91/100                     │
│    Value:             percentile 74 → 74/100  (P/E, P/B, P/S, EV/EBITDA…)    │
│    Quality:           F-Score 8/9, Z-Score 6.1, ROE/ROA/margins → 88/100     │
│    Graham IV:         MoS −46% → 12/100                                      │
│    Sentiment:         doc avg +0.34, 7d trend ↑, aspects: Product +0.5,      │
│                       Financials +0.6, Litigation −0.2 → 71/100              │
│    Analysts:          consensus Buy, PT $205 (+15%), 38 analysts → 78/100    │
├──────────────────────────────────────────────────────────────────────────────┤
│ 5. News & sentiment                                                          │
│    [Sentiment time chart: daily avg sentiment, last 90d, volume bars]        │
│    Date     Headline (color-coded)                    Sentiment  Aspects     │
│    Dec 20   "Nvidia beats Q3 estimates…"   🟢 +0.72   Product +0.8, …      │
│    Dec 18   "DOJ probes Nvidia deals…"     🔴 −0.55   Litigation −0.7, …    │
│    Dec 15   "TSMC raises capex…"           ⚪ +0.05   Supply chain +0.1     │
├──────────────────────────────────────────────────────────────────────────────┤
│ 6. Analyst ratings & targets                                                 │
│    Consensus: Buy (3.9/5) · 38 analysts · Distribution: 22 Buy / 12 Hold /   │
│    4 Sell · Target: $205 mean, $150 low, $260 high (+15% vs spot)            │
├──────────────────────────────────────────────────────────────────────────────┤
│ 7. Executives                                                                │
│    Jensen Huang — CEO (since 1991) · Colette Kress — CFO · …                 │
│    Insider activity (last 6m): 12 sells / 2 buys, net −$45M   [detail ▾]     │
├──────────────────────────────────────────────────────────────────────────────┤
│ 8. Analysis                                                                  │
│    [Short-term (1–3 months)]  [Long-term (12 months)]  tabs                  │
│    ── What the models said ──────────────────────────────────────────────    │
│    • Milosevic RF classifier: BUY (P=0.81) — strong quality + momentum       │
│    • Gradient-boosted ensemble: BUY (P=0.77)                                 │
│    • Value model: NEUTRAL — rich valuation vs sector median                  │
│    • Graham IV: OVERVALUED — price 85% above intrinsic value (MoS −46%)      │
│    • Sentiment model: POSITIVE — improving trend, no litigation spike        │
│    • Analyst consensus: BUY, PT +15%                                         │
│    ── Narrative (rule-based; AI-polished if enabled) ─────────────────────    │
│    Short-term: … Long-term: … Risks: … [Generated 2026-12-21, not advice]    │
├──────────────────────────────────────────────────────────────────────────────┤
│ 9. Peers & relative standing                                                 │
│    Peers: AMD · INTC · QCOM · AVGO …  [compare selected →]                   │
│    NVDA 87 A ▮▮▮▮▮▮ | AMD 71 B ▮▮▮▮▮ | INTC 44 D ▮▮▮ | sector median 58 C    │
└──────────────────────────────────────────────────────────────────────────────┘
```

**Section details**

1. **Header & price**: ticker, exchange, name, sector/industry, spot price, 1D/1W/1M/1Y change, 52-week range, market cap. Price chart: 1Y daily (toggle 3M/1Y/5Y), SMA50/SMA200 overlays, optional news-sentiment overlay (secondary axis), volume.
2. **Fundamentals**: valuation (P/E ttm, forward P/E, P/B, P/S, EV/EBITDA, PEG, dividend yield/payout), profitability (gross/operating/net margin, ROE, ROA, ROIC), growth (revenue, EPS, FCF growth YoY and 3-yr CAGR), balance sheet (D/E, current ratio, net debt/EBITDA, book value/share), cash flow (FCF, OCF, capex). Each metric shows sector-median comparison (▲/▼/●).
3. **Intrinsic value (Graham)**: intrinsic value V, margin of safety with its band label, and the inputs (EPS, growth g, bond yield Y) with a "How to read this" explanation (§6.6) — including the formula's known limitations for growth and asset-light businesses. Shown high on the page because it is a headline judgment, not a footnote.
4. **Score breakdown**: every pillar with raw inputs, percentile vs. universe, and the mapping to 0–100. Fully expandable; this is the explainability contract (see §6.7).
5. **News & sentiment**: reverse-chronological feed; each item color-coded by document sentiment (🟢 > +0.15, ⚪ −0.15…+0.15, 🔴 < −0.15) with aspect chips (e.g., `Earnings +0.6`, `Litigation −0.7`); click opens source. Time chart: daily mean sentiment (line) + article count (bars), 30/90/365-day windows; optional event markers (earnings, guidance).
6. **Analyst ratings**: consensus (Strong Buy→Sell), analyst count, rating distribution bar, mean/median/low/high 12-month target, implied upside %, target history sparkline.
7. **Executives**: officers (name, title, age, tenure, pay if available), board chair, insider transaction summary (6-month net buys/sells by officers & >10% owners) with link-out detail.
8. **Analysis**: two tabs.
   - **Short-term (1–3 months):** momentum/trend read, upcoming catalysts (earnings date, ex-dividend), recent news sentiment momentum, analyst revision trend.
   - **Long-term (12 months):** the composite view — model votes with probabilities, pillar strengths/weaknesses, valuation vs. growth (PEG-style commentary), quality assessment, key risks, and a rule-based narrative (optional AI polish, §7.4).
   - **"What the models said"** is always visible with per-model confidence and a plain-language reason string; models may disagree, and disagreement is shown, not hidden.
9. **Peers & relative standing**: peer tickers (Finnhub `/stock/peers`, free) as clickable chips plus a mini-table of peers' composite scores against the sector-median line, with a checkbox to send selected peers straight into the Compare view (§4.7). A score of 84 means little without the sector context it was percentile-ranked against — this section makes the ranking's reference class visible.

**Data-gap presentation (all pages).** Any metric that cannot be computed renders as `N/A` with a reason tooltip — never a zero, dash, or fabricated neutral: `ML: N/A — listed 2024, needs ≥ 3y history` · `P/E: N/A — negative earnings` · `Sentiment: N/A — no news in window`. Newly-listed and negative-earnings companies are common in a ~3,100-name universe; silent blanks look like bugs and silent zeros corrupt rankings (design principle 7).

### 4.4 Portfolio Builder (Modern Portfolio Theory)

A guided view that turns the ranked universe into an actual diversified portfolio using **Markowitz mean-variance optimization**, with every number explained. Entry point: a "Build portfolio" button in the main dashboard header, opening a wizard (HeroUI `Modal` + `Stepper`).

**Wizard parameters**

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
| Min market cap / liquidity | presets | $10B / $5M ADV | Ensures tradability; ADV converted to USD at the daily rate for European names (§5.1.5) |
| Investment amount | free number | optional | If set, weights are converted to share counts at last close |

**Risk profiles**

| Profile | Risk aversion γ | Target vol (ann.) | Behavior |
|---|---|---|---|
| Conservative | 8 | ~10% | Tilts toward min-variance; quality/dividend names |
| Balanced | 4 | ~15% | Near the max-Sharpe region |
| Growth | 2 | ~20% | Accepts more volatility for return |
| Aggressive | 1 | unconstrained | Max-Sharpe with looser caps |

**Methodology**

1. **Candidate pool** — tickers passing data-quality gates: ≥ 3 years of daily prices, complete composite score, liquidity floor.
2. **Expected returns μ** — raw historical mean returns are too noisy to optimize on. v1 blends two signals: shrunk historical annualized return and a **score-implied return** (composite score mapped to forward return via the walk-forward backtest's score→return relationship, §6.7). Black-Litterman blending (market equilibrium + composite-score views) is the post-v1 upgrade path.
3. **Covariance Σ** — daily returns over 3 years with **Ledoit–Wolf shrinkage** toward a constant-correlation target; the raw sample covariance is singular/noisy at this N.
4. **Optimization** (long-only convex QP):

```
maximize    μᵀw − (γ/2)·wᵀΣw
subject to  Σ wᵢ = 1
            w_min ≤ wᵢ ≤ w_max
            Σ_{i ∈ sector s} wᵢ ≤ sector_cap(s)
            wᵢ = 0 for excluded tickers
```

Solved with **scipy SLSQP** (direct QP solve with analytic gradients; a looser-tolerance retry handles the line-search edge case, and the start vector is deterministically tilted toward the highest-μ name to avoid a degenerate symmetric start). The same run also computes three reference portfolios on the frontier — **Min Volatility**, **Max Sharpe**, and the **user's risk-profile portfolio** — all displayed so the user sees where their choice sits.

**Results view (layout)**

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ Portfolio — Balanced · 15 stocks · S&P 500        [Save] [Export CSV] [↻]    │
│ Exp. return 11.8% · Vol 13.9% · Sharpe 0.71 · MaxDD (hist) −18.2%            │
├───────────────────────────────┬──────────────────────────────────────────────┤
│ 1. Allocation table           │ 2. Efficient frontier chart                  │
│  Ticker  Wt   Sector   Score  │   (vol vs return; MinVol, MaxSharpe and      │
│  MSFT    9.8% Tech     84     │    user portfolio marked)                    │
│  JPM     8.1% Fin      76     ├──────────────────────────────────────────────┤
│  …                            │ 3. Risk contribution (stacked bar per stock) │
├───────────────────────────────┴──────────────────────────────────────────────┤
│ 4. Sector donut  ·  5. Correlation heatmap of holdings                       │
├──────────────────────────────────────────────────────────────────────────────┤
│ 6. "Why this portfolio" — plain-language rule-based explanation (AI-polished  │
│    if enabled)                                                               │
│    • 41% of portfolio risk comes from Technology; the 35% sector cap binds…  │
│    • NVDA capped at 10% despite rank #1 — concentration guard                │
│    [AI-assisted explanation, not financial advice]                           │
├──────────────────────────────────────────────────────────────────────────────┤
│ ⚠ Model caveats (always visible): estimates from 3y history; MPT assumes…    │
└──────────────────────────────────────────────────────────────────────────────┘
```

**Explanation requirements (the "explain it" contract)**

- Every portfolio must render: expected return and volatility **with the estimation method named**; Sharpe ratio; **marginal risk contribution per holding** (which positions actually drive risk — often unintuitive); effective number of bets (1/HHI of risk contributions); **which constraints are binding** (max weight? sector cap?); and a comparison line vs. equal-weight-N and vs. the S&P 500 (vol, Sharpe, max drawdown over the same 3y window).
- The narrative is generated by the rule-based engine (§7.4) from the optimization payload (weights, μ, Σ diagnostics, binding constraints); if the optional NIM polish is enabled, the same grounding rules apply.
- **Caveats block is mandatory and non-dismissible**: MPT inputs are estimates; correlations rise in crises (diversification fails exactly when needed most); expected returns are the weakest input; historical max drawdown ≠ future; **mixed-currency portfolios** (US + European holdings) compute risk on local-currency returns — FX moves are not modeled or hedged in v1.

**Non-goals for this view:** no order execution, no brokerage connection, no automatic rebalancing trades — the output is an allocation proposal the user acts on elsewhere.

**Edge cases & guardrails**

- **Candidate pool too small** (filters leave fewer than N names): the wizard blocks on the review step with the exact shortfall ("Only 9 candidates pass your filters — need 15") and one-click relax actions (lower min score, raise sector cap).
- **Infeasible constraints** (e.g., excluded sectors + caps make Σw = 1 impossible): the solver returns a typed `infeasible` result and the UI names the conflicting constraints and suggests the minimal relaxation.
- **"How to read this" on the frontier chart**: x = annualized volatility, y = expected return; the curve is the best achievable return per unit of risk; a constrained portfolio sits slightly inside the curve — that gap is the price of the guardrails, and the UI says so.
- **Saved portfolios landing state**: previously saved allocations with date, parameters, and one-click reload — the view is never a dead end.

### 4.5 Cross-cutting UI Requirements

- **Design system: HeroUI** (formerly NextUI) is the mandated component library — all UI is built from HeroUI components (`Button`, `Card`, `Table`, `Modal`, `Tabs`, `Slider`, `Select`, `Chip`, `Progress`, `Tooltip`, `Navbar`, `Accordion`) on its Tailwind-based theme; no ad-hoc component styling outside HeroUI theme tokens. Custom visuals (charts, heatmaps) are wrapped in HeroUI `Card` for consistent surfaces.
- **Chart library: Recharts** — the single chart library for all views (React-idiomatic, vitest-testable, themeable from HeroUI tokens). No second chart library: the correlation heatmap is a custom CSS-grid component, not an ECharts import. All charts render through the shared chart kit (§4.5.1).
- Responsive: usable at 1280px+ desktop; tablet fallback stacks columns.
- Dark/light theme via HeroUI's built-in theme provider; sentiment colors accessible (not color-only — always pair color with emoji/label/number).
- All monetary values currency-formatted with locale **in the security's reporting currency**; portfolio-level aggregates convert to the base currency (default USD) using daily FX rates (§5.1.5); percentages 1 decimal.
- Empty/loading/error states for every panel — specified precisely in §4.8 (never blank, always actionable).
- Every AI-generated block carries a visible "AI-generated, not financial advice" tag and generation timestamp.
- **"How to read this" pattern**: every score, chart, and ratio has an info icon revealing a 2–3 sentence plain-language explanation (design principle 1). One shared HeroUI `Tooltip`/`Popover` component fed by a single help-content module — no per-screen copy drift.
- **Keyboard & accessibility**: `⌘K`/`Ctrl+K` global search; arrow-key row navigation with `Enter` to open; `Esc` closes modals; visible focus rings (HeroUI defaults); ARIA labels on all charts; `prefers-reduced-motion` respected.
- **Onboarding & empty states**: first run shows a 3-step guide (choose universe → scan the ranked list → build a portfolio) as dismissible HeroUI `Card` callouts inside the real UI — no modal tour. Every empty state says what will appear here and how to get it ("No watchlist stocks yet — tap ★ on any row").
- **UX writing tone**: numbers first, plain language, jargon only with an inline tooltip; hedged claims ("model estimates", "historically") rather than predictions.

#### 4.5.1 Interactive charts & visualization standard

Charts are first-class analysis tools, not decoration. Every chart in the app follows this standard.

**Shared chart kit** (`frontend/src/components/charts/`): every chart renders inside `ChartCard`, which provides — uniformly — a title, "as of" date chip, `HowToRead` help affordance, loading skeleton, empty state, error state with retry (§4.8), and an ARIA label + **data-table fallback** (a visually-hidden table of the underlying points, so screen-reader and no-JS users get the numbers, not just pixels).

**Interactivity requirements per chart:**

| Chart | Interactions |
|---|---|
| Price chart (company) | Crosshair with date/OHLC/volume tooltip; zoom + pan (brush) with a "reset zoom" affordance; range toggles (3M/1Y/5Y); legend toggles for SMA50/SMA200 and the sentiment overlay; hover syncs a date readout |
| Sentiment time chart | Hover tooltip (date, mean sentiment, article count); **click a day → filters the news feed below to that date** (chart-driven filtering, clearable); window toggles 30/90/365d |
| Efficient frontier | Hover any point → tooltip with that portfolio's top-5 holdings and vol/return; MinVol, MaxSharpe, and the user's portfolio are distinct clickable markers; clicking a reference marker shows its allocation side-by-side with the user's |
| Risk contribution | Horizontal bars sorted descending; hover shows exact % and the holding's weight; clicking a holding navigates to its company page |
| Correlation heatmap | Hover a cell → pair names + coefficient; click a cell → highlights both tickers' rows in the allocation table |
| Sector donut | Hover/click a slice → sector weight + holdings count; slice click filters the allocation table to that sector |
| Compare radar | Legend toggles per ticker (2–4 overlaid); hover an axis → all tickers' values on that pillar |
| Ranked-list pillar mini-bars | Hover a bar → pillar name, score, and one-line reason |

**Visual language:** colors come only from HeroUI theme tokens (semantic: positive/negative/neutral map to the same tokens as sentiment chips); one accent color per data series, consistent across all charts (e.g., sentiment is always the same hue everywhere); axes labeled with units; gridlines subtle; no 3D, no gratuitous animation (and `prefers-reduced-motion` disables what remains).

**Honesty rules (design principles 1 & 3):** a chart never shows a value that isn't also reachable as text (tooltip + data-table fallback + the underlying panel); estimated quantities (expected return, sentiment) are labeled as estimates in the chart subtitle; truncated/winsorized data says so (e.g., the frontier note "constrained portfolio sits inside the curve — the price of your guardrails").

**Performance:** long series downsampled for rendering (LTTB) with full fidelity retained in tooltips; charts memoized; a chart never re-renders on unrelated state changes.

### 4.6 App shell, navigation & information architecture

- **Global HeroUI `Navbar`** on every page: brand, primary nav (**Dashboard · Portfolio · Compare · Watchlist**), global search trigger (`⌘K`), theme toggle, and a data-freshness indicator (status dot + "as of" tooltip).
- **Information architecture maps 1:1 to the three user jobs**: "What should I look at?" → Dashboard (ranked list); "Tell me about this company" → Company page; "What should I own?" → Portfolio Builder. Compare (F17) is a mode entered from row selection and also reachable from the nav.
- **Consistent page-header pattern**: H1 title + context chips (universe, as-of date) + exactly one primary action on the right — identical placement on all three pages.
- **Breadcrumbs**: `Dashboard / NVDA` on company pages; `Dashboard / Portfolio` in the builder.
- **Deep-linkable state**: filters, universe, portfolio parameters, and compare selection serialize to URL query params — every view is shareable and bookmarkable.
- **Closing the loop between views**: ranked row → company page (primary path); company page → "★ Add to watchlist" (the watchlist doubles as the portfolio candidate list — the Portfolio Builder's universe selector includes it, §4.4); portfolio result → click a holding → its company page. The three views form one continuous analysis loop, not three separate tools.

### 4.7 Compare view (F17)

Side-by-side comparison of 2–4 tickers, entered from the ranked list's compare-selection bar or the company page's "Compare with…" action.

- **Rows are metrics, columns are tickers** (metrics read vertically, companies horizontally — the natural scan direction when comparing a handful of names): composite score + grade, six pillar scores, intrinsic value + margin of safety, valuation multiples, profitability, growth, risk band, dividend yield, analyst consensus + implied upside, and 1Y price change.
- **Best-in-row highlighting**: the leading value per metric row is subtly emphasized (HeroUI `Chip`), so differences pop without reading every cell.
- **Delta column**: each ticker's value vs. the group median, so "is 38 P/E expensive?" is answered relative to the actual comparison set, not the whole market.
- **Normalized radar/spider chart** of the six pillars for shape-of-quality comparison (HeroUI `Card` wrapper).
- **Shared "how to read" footer** and the same N/A-with-reason rules as the company page.

### 4.8 Error handling & user transparency

Errors are honest, actionable, and never silent. This section is the contract for what a user sees when something goes wrong — it operationalizes design principle 7 ("data gaps are stated, not papered over") for failure, not just absence.

**Never rules:** never a blank section; never a raw stack trace or HTTP code with no explanation; never a dead end (every error offers a next action); never an error that silently hides data the user could still use.

**Error taxonomy and presentation:**

| Class | Example | What the user sees |
|---|---|---|
| **Data unavailable** | No analyst coverage for a small-cap | Inline `N/A — reason` in the metric's place ("N/A — fewer than 5 analysts cover APLE"); rest of the page fully functional |
| **Provider outage** | Yahoo prices down, circuit breaker open (§5.1.2) | Amber panel banner: "Live price data is temporarily unavailable (source: Yahoo Finance). Showing last synced data from 21 Dec, 22:04 UTC." Data still renders, clearly dated; `[Retry]` button |
| **Partial scoring** | ML pillar missing for a 2024 listing | Confidence badge shows `5/6`; score breakdown lists the missing pillar with its reason; composite re-normalized and labeled as such |
| **Invalid input** | Compare with 5 tickers; portfolio N = 80 | Inline field-level message next to the control ("Compare up to 4 tickers — remove one"), never a modal; the control keeps the user's input for editing |
| **Section failure** | One API call fails while others succeed | Only that panel shows an error card: "Couldn't load analyst ratings. [Retry]" — siblings render normally |
| **Page failure** | Company endpoint 500s | Page-level fallback with the ticker still visible, `[Retry]` and `[Back to dashboard]`; correlation ID shown for support |
| **Action failure** | Save portfolio fails | HeroUI toast: "Portfolio wasn't saved — the server didn't respond. [Retry]"; the wizard state is preserved so retry is one click |
| **Stale data** | Fundamentals older than threshold | Amber/red freshness flag per §4.2 — a warning, not an error; data stays usable |

**API error contract (RFC 7807).** All non-2xx responses return `application/problem+json`:

```json
{
  "type": "https://finanalyzer2.dev/errors/provider-unavailable",
  "title": "Data source temporarily unavailable",
  "detail": "Price data for NVDA is temporarily unavailable. Last synced data is shown.",
  "status": 503,
  "correlation_id": "01JGQ9..."
}
```

- `detail` is user-safe plain language (no stack traces, no provider internals, no SQL — working agreement §2); machine-readable `type` lets the frontend map error classes to presentation (the table above) without string-matching messages.
- Every response (success and error) carries an `X-Correlation-ID` set by middleware; the frontend includes it in error cards and toasts, and the structured logger emits the same ID — a user-reported `correlation_id` pinpoints the exact server log line.
- Typed exception hierarchy (`ProviderError`, `NoDataError`, `ValidationError`, `ScoringError`, …) maps 1:1 to problem `type`s via FastAPI exception handlers — handlers never leak internals by default.

**Frontend error infrastructure:** one typed API client error class parsed from the problem envelope; a global `ErrorBoundary` per route + per-chart (a broken chart must not blank the page); a `useRetry` pattern (idempotent GETs retry with backoff, mutations never auto-retry); a single toast system for background-action failures; all error copy lives in the same central help-content module as `HowToRead` text, so tone stays consistent ("hedged, plain, actionable").

**Degradation over failure:** whenever partial data is usable, show it with its caveats rather than failing the whole view — a company page with 4 of 6 pillars is still worth rendering, with the gaps labeled.

---

## 5. Data Architecture

### 5.1 Data Domains & Sources

Sources below were verified against vendor documentation and live issue trackers as of 2026-12-21. **Stability** reflects observed reliability of the free tier for bulk use: 🟢 stable (documented limits, no auth churn), 🟡 usable with care (rate limits or known endpoint breakage), 🔴 not viable for bulk.

| Domain | Fields | Primary source | Fallback(s) | Refresh | Stability |
|--------|--------|----------------|-------------|---------|-----------|
| Universe & metadata | ticker, name, exchange, sector, industry, index membership, reporting currency | **SEC EDGAR** `company_tickers.json` + `company_tickers_exchange.json` (US; free, no auth) + Euro Stoxx 50 / DAX constituent lists (Wikipedia index pages) | Nasdaq screener CSV, yfinance profile | Weekly | 🟢 |
| Prices | OHLCV daily, splits, dividends | **yfinance** `history()` (bulk `yf.download`) | Stooq CSV (⚠ now behind bot-check), Alpha Vantage (25 req/day free — 🔴 for bulk) | Daily | 🟡 |
| Fundamentals (snapshot) | market cap, P/E, fwd P/E, P/B, P/S, EPS, dividend yield, beta, 52w range, book value | **yfinance** `info`/`fast_info` | Finnhub `/stock/metric` (free), FMP (key) | Daily | 🟡 |
| Fundamentals (statements) | income statement, balance sheet, cash flow (annual + quarterly, 4–5 yrs) | **SEC EDGAR XBRL** — nightly bulk `companyfacts.zip` + `companyconcept` API (US; free, no auth, 10 req/s) | yfinance statements — **primary for European names** (EDGAR doesn't cover them; ⚠ known gaps: quarterly EPS rows missing, yfinance #3083) | Quarterly | 🟡 |
| Analyst data | consensus rating, rating distribution, target mean/median/low/high, analyst count, revisions | **Finnhub** `/stock/recommendation` (US; free) + **yfinance** `analyst_price_targets` (all markets) | yfinance-only for European names (Finnhub recommendations are US-focused) | Daily | 🟡 |
| News | title, summary, URL, publisher, publish datetime, tickers | **Finnhub** `/company-news` (US; free: 1 yr history + real-time) | yfinance `get_news` — **primary for European names** (Finnhub company news is North-America-only), GDELT for breadth | Hourly (US) / 4-hourly (EU) | 🟢 |
| Executives & insiders | officers (name/title/age), insider transactions | **Finnhub** `/stock/insider-transactions` (free) + **SEC EDGAR** Form 3/4/5 | yfinance `info` (companyOfficers), `insider_transactions`, FMP | Weekly | 🟢 |
| Earnings calendar | next earnings date, EPS/revenue estimates | **Finnhub** `/calendar/earnings` (free: 1 month history + updates) | yfinance calendar, FMP | Daily | 🟢 |
| FX rates | daily EURUSD, GBPUSD, CHFUSD (display conversion, §5.1.5) | **yfinance** FX pairs (`EURUSD=X`, …) | — | Daily | 🟢 |
| Bond yields | AAA corporate bond yield (Graham formula input, §6.6) | **FRED** `AAA` series (free API key, documented limits) | yfinance `^Y` indices | Weekly | 🟢 |
| Peer groups | peer ticker lists per company (relative-standing section, §4.3.8) | **Finnhub** `/stock/peers` (free) | sector/industry grouping computed locally from `company` table | Weekly | 🟢 |

**Why this split.** The most stable free sources are the ones with documented, contractual limits and no scraping surface: SEC EDGAR (10 req/s, no API key, nightly bulk ZIPs, real-time JSON APIs) and Finnhub free tier (60 calls/min, documented per-endpoint free coverage). yfinance remains the pragmatic choice for prices and quote-level fundamentals because nothing free matches its breadth, but it is an unofficial scraper of Yahoo endpoints — it breaks silently and often (see §5.1.4), so it is never the sole source for any domain.

#### 5.1.1 Rate-limit math (why the refresh budget is 4 h on free tiers)

The binding constraint is the fundamentals snapshot: ~3,100 tickers × 1 `info` call each. yfinance has no documented limit, but Yahoo throttles aggressively; empirically ~1–2 req/s sustained is safe → **25–50 min**. Finnhub free tier is 60 calls/min = 3,600/h; news (hourly, incremental) and analyst data (daily) fit comfortably. EDGAR statements come from one nightly bulk ZIP (~1–2 GB), not per-ticker calls. Prices: `yf.download` batches ~50 tickers/request → ~60 requests for the full universe. Total sequential worst case ≈ 2–3 h; the 4 h budget includes retries and backoff. v1 is **free-tier only** (decision 2026-12-21); if refresh times become painful, FMP Starter (~$19/mo, 300 req/min) is the documented upgrade path — a latency purchase, not a coverage purchase.

#### 5.1.2 Provider verification protocol (contract tests)

Every provider implementation ships with a **contract test suite** run nightly in CI and on a schedule in production:

1. **Golden tickers**: a fixed set of 10 tickers spanning sectors (AAPL, JPM, XOM, UNH, …) must return schema-valid, non-empty, fresh data for every domain the provider claims.
2. **Schema assertions**: response fields match the provider's documented schema (catches silent field renames).
3. **Freshness assertion**: latest price date ≤ 1 trading day old; latest news ≤ 24 h old.
4. **Failure-mode assertions**: a deliberately invalid ticker must raise a typed error (verifies the provider distinguishes "no data" from "error", per yfinance #3119).

A provider failing its contract test is automatically demoted in the `ProviderChain` priority order and flagged in `/admin/health`.

#### 5.1.3 Known-broken / constrained endpoints (as of 2026-12-21)

| Endpoint | Status | Design consequence |
|----------|--------|--------------------|
| yfinance analyst upgrades/downgrades (`get_upgrades_downgrades`) | **Broken since 2026-11-12** (issue #3061, 33 comments, unfixed) | Rating *revision trend* (§6.5) computed from Finnhub recommendation history instead; yfinance used only for price targets |
| yfinance `quarterly_financials` EPS rows | **Missing fields** (issue #3083) | Statements sourced from EDGAR XBRL, not yfinance |
| yfinance cookie/SSL failures | Recurring (`Invalid Cookie` #2495, curl SSL #2463) | curl_cffi pinned version; retry with backoff; never sole source |
| yfinance silent error-as-data | Documented (#3119) | Response validation in every ingestion step (§5.3) |
| Alpha Vantage free tier | 25 requests/day — unusable for a ~3,100-ticker universe | Dropped from fallback chain except as last-resort single-ticker fallback |
| Stooq bulk CSV | Now behind JavaScript bot-check | Dropped from v1; revisit if it stabilizes |
| Finnhub price targets | Premium-only | Price targets from yfinance (all markets); rating distribution from Finnhub free (US) |
| Finnhub `/company-news`, `/stock/recommendation` | **North-America-only coverage** | European names route to yfinance news / yfinance analyst data (§5.1.5) |
| Finnhub company profile v1, executives, financial statements | Premium-only | Officers from yfinance; statements from EDGAR |

#### 5.1.4 Licensing & terms

- **SEC EDGAR**: US-government data, free for any use; requires a declared `User-Agent` header (`Sample Company Name AdminContact@domain`) and ≤ 10 req/s. No CORS — server-side access only (fine: all ingestion is backend).
- **Finnhub free tier**: personal-use license, 60 calls/min hard cap; exceeding returns HTTP 429. Attribution required in UI data-source footer.
- **yfinance**: explicitly "intended for research and educational purposes", personal use per Yahoo's terms — acceptable for this single-user/small-team tool; not licensed for redistribution or commercial resale. This constraint is a stated product boundary (§2.2 non-goals).
- **FMP / paid tiers**: not used in v1 (free-tier decision, 2026-12-21). If adopted later, commercial-use terms apply; keys via env vars only.

#### 5.1.5 European coverage (Euro Stoxx 50 + DAX) & currency handling

The universe includes ~90 European large caps (Euro Stoxx 50 + DAX 40). Per-domain adjustments:

| Domain | US path | European path |
|---|---|---|
| Universe | EDGAR ticker files | Constituent lists from Wikipedia index pages (weekly), joined with yfinance profiles for sector/industry |
| Statements | EDGAR XBRL (authoritative) | yfinance statements (degraded — known gaps, §5.1.3); Quality pillar computes F-Score/Z-Score only where fields exist, else N/A with reason |
| News | Finnhub (hourly) | yfinance `get_news` (4-hourly cycle — only ~90 tickers, cheap); GDELT as breadth fallback |
| Analyst data | Finnhub + yfinance | yfinance only; Analysts pillar degrades gracefully (§6.5) |
| Insiders | Finnhub + EDGAR Form 4 | yfinance `insider_transactions` where available; section renders N/A otherwise |

**Currency handling.** Each company stores its reporting currency (USD, EUR, …). Prices, fundamentals, and per-company metrics are always shown in the reporting currency. Portfolio math (returns, covariance, optimization) runs on **local-currency returns**; portfolio-level aggregates (expected return, volatility) are displayed in the user's base currency (default USD) via daily FX rates. FX movements are not modeled, hedged, or attributed in v1 — the portfolio caveats block states this explicitly. The liquidity floor (§4.4) is currency-aware (ADV converted to USD at the daily rate).

**Provider abstraction (critical requirement).** All ingestion goes through a `DataProvider` interface with one method per data domain in the table above — `get_universe`, `get_prices`, `get_fundamentals`, `get_statements`, `get_analyst_data`, `get_news`, `get_officers`, `get_insider_tx`, `get_calendar`, `get_fx_rates`, `get_bond_yields`, `get_peers` (implementations return `NoDataError` for domains they don't cover, e.g. Finnhub news for European tickers) — with named implementations (`YFinanceProvider`, `FinnhubProvider`, `EdgarProvider`, `FredProvider`, …) and a `ProviderChain` that tries sources in priority order, records per-provider health, and falls back automatically. The original tool's hard dependency on a single Yahoo endpoint is the known failure mode this design eliminates. Rate limiting (token bucket per provider, sized to each provider's documented limit — §5.1.1), exponential backoff, and response caching are built into the chain. **No domain may have a single-source dependency**: every domain in the table above has at least one viable fallback, and the chain's per-provider health is surfaced in `/admin/health`.

### 5.2 Storage

- **PostgreSQL** (primary store): universe, fundamentals snapshots + statements, analyst data, executives, scored news, model outputs, composite scores, refresh audit log.
- **SEC EDGAR bulk files** (local cache of `companyfacts.zip` + `submissions.zip`, re-downloaded nightly): the authoritative statement source for US names — cheaper and more reliable than per-ticker API calls, and it carries filing dates needed for point-in-time feature discipline (§6.1). European names use yfinance statements instead (§5.1.5).
- **Parquet files / object store** (or Postgres table partitioned by date) for daily price history used in backtests and indicator computation.
- **Redis** (optional, post-v1): hot cache for dashboard queries; v1 can serve from Postgres + in-process LRU given the read-heavy, small-dataset profile.
- **Embedding/vector store** (optional, post-v1): for news dedup and retrieval-augmented narrative enhancement.

Key tables (logical):

```
company(ticker PK, cik, name, exchange, sector, industry, currency, is_sp500, active)
price_daily(ticker, date, open, high, low, close, adj_close, volume)  PK(ticker,date)
fundamentals_snapshot(ticker, as_of, json_payload, source)            PK(ticker,as_of)
statement(ticker, period, period_end, stmt_type, json_payload, source, filed_at)  PK(ticker,period,stmt_type,source)
analyst_data(ticker, as_of, consensus, mean_target, low, high, count, distribution_json, source)
news_item(news_id PK, ticker, published_at, title, summary, url, publisher, source, hash UNIQUE(ticker,hash))
news_sentiment(news_id FK, doc_score, doc_label, aspects_json, model_name, model_version, scored_at)
executive(exec_id PK, ticker, name, title, age, since)
insider_tx(tx_id PK, ticker, person, role, tx_type, shares, value, tx_date, source)
earnings_calendar(ticker, earnings_date, eps_estimate, revenue_estimate, hour)  PK(ticker,earnings_date)
valuation_graham(ticker, as_of, eps, growth_g, bond_yield_y, intrinsic_v, price, margin_of_safety, source)  PK(ticker,as_of)
bond_yield(series, date, value)  PK(series,date)   -- e.g. FRED AAA
model_output(ticker, model_name, model_version, run_at, probability, label, features_json)
score(ticker, run_id, pillar, raw_value, normalized, weight, rank)    PK(ticker,run_id,pillar)
composite_score(ticker, run_id, score, grade, rank, computed_at)
portfolio(portfolio_id PK, created_at, params_json, universe, solver, status)
portfolio_holding(portfolio_id FK, ticker, weight, shares, sector, composite_score, exp_return, risk_contribution)
portfolio_metrics(portfolio_id PK, exp_return, exp_vol, sharpe, max_drawdown_hist, effective_n, binding_constraints_json, computed_at)
refresh_log(run_id, started_at, finished_at, universe_size, per_pillar_status_json)
provider_health(provider, domain, last_success_at, last_failure_at, consecutive_failures, status)
```

Notes: `cik` on `company` is required for EDGAR joins (ticker↔CIK mapping from `company_tickers.json`). `currency` (reporting currency) drives display conversion and the European paths (§5.1.5). `filed_at` on `statement` enables point-in-time feature construction. `source` columns make provenance queryable (which provider supplied each row — needed for the §5.1.2 contract tests and the cross-source reconciliation check in §10). `earnings_calendar` was missing from v1.0 despite being a listed data domain and a short-term-analysis input (§4.3, section 7).

### 5.3 Ingestion Pipeline

Scheduled jobs (v1: APScheduler + Postgres-backed job queue; Celery + Redis is the documented scale-up path — see §7.2):

1. **Universe refresh** (weekly): rebuild ticker list from EDGAR files (US) + Euro Stoxx 50 / DAX constituent lists (Europe), mark index membership and reporting currency.
2. **Price sync** (daily post-close): fetch OHLCV for all tickers; upsert; compute derived indicators (SMA50/200, 52w range, 6m/12m momentum, annualized volatility).
3. **Fundamentals sync** (daily, chunked): snapshots via yfinance; statements via **SEC EDGAR bulk `companyfacts.zip`** (one nightly download, parsed locally) with per-ticker `companyfacts` API calls only for tickers missing from the bulk file; validate schema; flag missing.
4. **News sync** (hourly US / 4-hourly EU): Finnhub for US tickers, yfinance `get_news` for European tickers (§5.1.5); dedupe by URL/title-hash (§6.4); enqueue sentiment scoring. Initial backfill: ~1 year of history per US ticker from Finnhub's free tier (90 days is the minimum viable window for sentiment charts — decision 2026-12-21).
5. **Sentiment scoring** (continuous worker): document polarity + ABSA on new items.
6. **Analyst & executives sync** (daily/weekly): rating distribution from Finnhub, price targets from yfinance (FMP fallback), insider transactions from Finnhub + EDGAR Form 4, officers from yfinance.
7. **Scoring run** (daily after 2–4): compute all pillar scores + composite; write `score`, `composite_score`, `model_output`; publish run.
8. **Narrative generation** (on-demand + nightly for top 100): rule-based narratives always; optional NIM polish batch only when the feature flag is on.
9. **Canary probes** (every 15 min): one lightweight request per provider per domain; repeated failures open that provider's circuit breaker and alert **before** bulk jobs run against a dead source.

Idempotency: every job is upsert-based and safe to re-run; each scoring run gets a `run_id` so the dashboard can pin or compare runs. A run is only "published" when all pillars complete; partial runs are visible only in admin tooling.

**Response validation ("error-as-data" defense).** yfinance can report failure three ways — an exception, an empty result, or the error embedded in the returned data (yfinance #3119). Every ingestion step therefore validates responses, not just absence of exceptions: non-empty result set, schema-conformant fields, and freshness checks against the §4.2 staleness thresholds. A "successful" call returning an empty frame is recorded as a provider failure and triggers the fallback chain.

---

## 6. Analysis & Ranking Methodology

The composite score is a weighted aggregate of **six pillars**. Each pillar is normalized to 0–100 (cross-sectional percentile within the current universe unless noted), then combined. Weights are configurable (default below) and the UI always shows the decomposition.

### 6.1 Pillar 1 — ML Long-Horizon Classifier (Milosevic method, modernized)

**Provenance.** Milosevic (2016), arXiv:1603.00751: a Random Forest trained on 8 per-company indicators to predict whether the share price will be **at least 10% higher one year later**; reported accuracy 76.5% (paper) / 71% (tool README). Original feature set:

1. Market Capitalization
2. Book Value
3. Dividend Yield
4. Earnings Per Share
5. P/E Ratio
6. Price/Book Ratio
7. Price/Sales Ratio
8. Current stock price

**Modernization for v1 (keeping the paper's spirit, fixing its weaknesses):**

- **Label:** `y = 1` if `adj_close(t+1y) / adj_close(t) − 1 ≥ 10%`, else `0` (adjusted closes handle splits/dividends; the original used raw Yahoo quotes).
- **Features:** the original 8 **plus** a documented extension set, because raw price/level features (price, market cap, book value) are non-stationary and sector-biased:
  - Sector-relative valuation z-scores: P/E, P/B, P/S, EV/EBITDA, PEG vs. sector median
  - Absolute valuation: **Graham margin of safety (§6.6)** — gives the classifier an intrinsic-value anchor, not just relative cheapness
  - Profitability & quality: ROE, ROA, gross margin, FCF margin
  - Growth: revenue growth YoY, EPS growth YoY
  - Momentum: 6m and 12m total return, distance from 52w high
  - Risk: annualized volatility (1y), Altman Z-Score
  - The 8 original features are retained (market cap and price log-transformed) so the paper's method remains an identifiable subset; an ablation flag lets the UI show "paper-strict" vs "extended" model outputs.
- **Model:** Random Forest (as in the paper) as the reference model, plus a gradient-boosted ensemble (LightGBM/XGBoost) as a challenger. Both are shown on the company page ("what the models said").
- **Training protocol:** walk-forward/expanding-window CV by test year with a 12-month embargo, on monthly point-in-time snapshots (first-reported SEC facts, point-in-time S&P 500 membership); class imbalance handled with class weights. Report within-month AUC, decile spread, accuracy, precision/recall per fold. **No random k-fold CV** (leakage). Current implementation: features-v2, see docs/ml-pipeline.md.
- **Point-in-time discipline:** features must be computed from data *as known at date t* (statement data lagged by filing delay — enabled by EDGAR `filed_at`; no survivorship-bias-free claim in v1 — documented limitation; universe history from current index membership is acceptable for v1 with a caveat).
- **Output:** `P(up ≥10% in 1y)` ∈ [0,1] per ticker → pillar score = percentile of probability across universe × 100. Also emitted: label (`BUY` if P ≥ 0.6, `HOLD` 0.4–0.6, `AVOID` < 0.4) and top-5 SHAP feature contributions for the explainability panel.

### 6.2 Pillar 2 — Value

Cross-sectional value score from sector-relative ranks of: P/E (ttm & forward), P/B, P/S, EV/EBITDA, EV/FCF, dividend yield, PEG, shareholder yield. Sector-relative z-scores averaged (equal weight), inverted where lower-is-better, mapped to 0–100 percentile. Financials/REITs use sector-appropriate metric subsets.

### 6.3 Pillar 3 — Quality & Financial Health

- **Piotroski F-Score (0–9)** computed from statements: ROA>0, OCF>0, ΔROA>0, accruals (OCF>NI), Δleverage↓, Δcurrent ratio↑, no share issuance, Δgross margin↑, Δasset turnover↑.
- **Altman Z-Score** (bankruptcy risk; adapted for non-manufacturers where applicable).
- Profitability: ROE, ROA, ROIC, gross/operating margins (sector-relative).
- Pillar score = weighted blend (F-Score 40%, Z-Score 20%, profitability 40%), percentile-normalized.

### 6.4 Pillar 4 — News Sentiment & Aspect Sentiment

- **Document sentiment:** transformer classifier (FinBERT-class, e.g. `ProsusAI/finbert` or equivalent) → score ∈ [−1, +1], label pos/neu/neg.
- **Aspect-based sentiment analysis (ABSA):** per-news aspects from a fixed financial taxonomy — `Earnings`, `Guidance`, `Product`, `Litigation/Regulatory`, `M&A`, `Management`, `Macro`, `Supply chain`, `Analyst action` — each with its own polarity. Implementation: zero-shot NLI or LLM-based extraction in v1 (simpler, no training data needed), upgradeable to a trained ABSA model later.
- **Company-level aggregation:**
  - Recency-weighted mean document sentiment (half-life 14 days).
  - Sentiment momentum: 7d mean − 30d mean (trend).
  - Aspect profile: per-aspect weighted means; litigation/regulatory negatives weighted higher (risk flag).
  - Volume anomaly: article-count z-score (sudden coverage spikes).
- **Dedup before aggregation:** near-duplicate headlines (syndicated copies of the same story across outlets) are clustered (URL normalization + title hash + embedding cosine > 0.92 via a small sentence-embedding model, e.g. `all-MiniLM-L6-v2`, §8.3) and only one representative per cluster contributes to sentiment aggregates — otherwise syndication triple-counts a single event.
- **Pillar score:** blend of recency-weighted sentiment (50%), momentum (25%), aspect balance (15%), volume-anomaly penalty (10%). Companies with no recent news get a neutral 50 with a "low coverage" flag rather than a fake score.

### 6.5 Pillar 5 — Analyst Consensus

- Inputs: consensus rating (1–5), rating distribution skew (buys vs sells), mean target vs. spot (implied upside), target breadth (analyst count), 3-month rating-revision trend.
- **Data sourcing note:** rating distribution and its history come from Finnhub `/stock/recommendation` (free, stable); price targets come from yfinance `analyst_price_targets` (FMP fallback) because Finnhub's price-target endpoint is premium-only and yfinance's upgrades/downgrades feed is currently broken (§5.1.3). If yfinance targets fail, the pillar degrades gracefully: consensus + revision trend still score, implied-upside component is dropped and weights re-normalized.
- Score = weighted blend (implied upside 40%, consensus 30%, revision trend 20%, breadth 10%), percentile-normalized. Low-breadth (<5 analysts) names flagged.

### 6.6 Pillar 6 — Intrinsic Value (Benjamin Graham's revised formula)

**Provenance.** Benjamin Graham's *revised* intrinsic-value formula (The Intelligent Investor, 1974 edition; popularized by Graham's 1962/1974 revisions and widely cited since):

```
V = [ EPS × (8.5 + 2g) × 4.4 ] / Y

EPS  = trailing twelve-month diluted earnings per share (reporting currency)
8.5  = Graham's base P/E for a zero-growth company
2g   = growth premium: g = expected 7–10 year EPS growth rate (%), ×2
4.4  = Graham's 1962 baseline yield on AAA corporate bonds (%)
Y    = current yield on AAA corporate bonds (%)
```

The bond-yield term is what makes the formula *revised* rather than the original 1949 version — it deflates valuations when rates are high and inflates them when rates are low, keeping the multiple comparable across rate regimes.

**Inputs (all free-tier sourced):**

| Input | Source | Notes |
|---|---|---|
| EPS (ttm, diluted) | yfinance `info` / EDGAR XBRL | Reporting currency (§5.1.5) |
| g (expected growth) | yfinance `growth_estimates` (analyst 5y) | Capped to [−5%, +15%] — see guardrails |
| Y (AAA corporate bond yield) | **FRED** `AAA` series (free API key, no auth churn) | US names; European names use the same US AAA baseline (documented simplification — most EU large caps' discount context tracks global rates) |

**Margin of safety (MoS):**

```
MoS = (V − price) / V
```

Displayed as a percentage with a plain-language band: **≥ +30% attractive · +10…30% fair · −10…+10% fully valued · < −10% overvalued** (bands configurable).

**Guardrails (the formula is crude — the design treats it honestly):**

- **g is capped to [−5%, +15%]**: the 2g term explodes for high-growth names (a 30% growth assumption doubles the multiple) and Graham himself warned against projecting fast growth far out. Analyst 5y estimates are the least-bad free source; the cap keeps the output sane.
- **EPS ≤ 0 → pillar is N/A** with reason ("negative earnings — Graham formula undefined"); no fabricated value. This affects a large share of a ~3,100-name universe — the confidence badge (§4.2) reflects it.
- **Financials/REITs**: EPS-based valuation is structurally misleading for banks (reserve/leverage accounting); the pillar computes but is flagged "low applicability" in the breakdown.
- **Known limitations surfaced in the UI**: the formula ignores balance-sheet strength, cash flow, and moat; 4.4/Y assumes US-rate context; it is a screening heuristic, not a DCF. The "How to read this" popover states all of this (design principle 1).

**Pillar score:** MoS mapped to 0–100 via a monotonic mapping (MoS ≥ +50% → 100; MoS = 0 → 50; MoS ≤ −50% → 0), linear in between, then cross-sectionally winsorized at the 1st/99th percentile. Raw V, price, MoS, and all inputs are stored and shown — the mapping is never the only thing visible.

**Relationship to Pillar 2 (Value):** they are complementary, not redundant — Value is *relative* (cheap vs. sector peers), Graham IV is *absolute* (price vs. an intrinsic-value estimate). A stock can be the cheapest in an expensive sector (high Value, low Graham) or vice versa; showing both prevents the classic value-trap and growth-trap misreads. Their correlation is monitored in the validation harness (§6.7).

### 6.7 Composite Score & Ranking

```
composite = w1·ML + w2·Value + w3·Quality + w4·Graham + w5·Sentiment + w6·Analysts
defaults: w = (0.25, 0.12, 0.22, 0.16, 0.13, 0.12)
```

- Weights configurable in admin settings; presets: `Balanced` (default), `Quality-tilt` (w3=0.32), `Value-tilt` (w2+w4=0.38 split evenly), `Sentiment-tilt` (w5=0.22).
- Missing pillar → re-normalize over available weights; if > 3 pillars missing, score is `N/A` and the row is greyed.
- Grades: A ≥ 80, B ≥ 65, C ≥ 50, D ≥ 35, E < 35.
- Rank stability: rank changes between runs surfaced with ▲/▼ arrows (needs previous published run).
- **Validation harness (CLI):** for any weighting/model config, run the walk-forward backtest — at each rebalance date, form decile portfolios by composite score, hold 12 months, report decile spread, IC (information coefficient), hit rate vs. benchmark, **and per-pillar IC including the Graham pillar** (its standalone predictive power is measured, not assumed). This is how weights get tuned honestly (and it guards against the "aggregate of correlated signals" trap).

### 6.8 Why these pillars (research grounding)

- **Factor investing literature:** value, quality, momentum, size, and low-volatility premia are the documented, persistent cross-sectional effects (Fama–French 3/5-factor; Jegadeesh–Titman momentum; Novy-Marx gross profitability; Blitz–van Vliet low-vol). Pillars 1–3 operationalize value/quality/momentum within a single-name ranking.
- **Piotroski (2002):** F-Score separates winners from losers among value stocks; high-F portfolios historically outperform.
- **Altman (1968):** Z-Score as distress risk control — a long-term ranking should down-weight bankruptcy-risky names.
- **News/sentiment:** news volume and tone lead price for event-driven names; ABSA adds granularity (a company can have positive product news and negative regulatory news — document-level polarity alone hides this).
- **Graham (1949/1962/1974):** the revised intrinsic-value formula (§6.6) provides an absolute-valuation anchor with an explicit margin of safety — the canonical value-investing discipline, and a deliberate counterweight to the purely relative Value pillar.
- **Milosevic (2016):** the ML pillar is the paper's direct contribution, retained as the flagship method per product intent.
- Known criticism (Arnott/Harvey factor-mining critique, crowding, transaction costs) is addressed by the validation harness (§6.7) and by showing raw inputs, not just scores.

---

## 7. System Architecture

### 7.1 High-Level Architecture

```
┌─────────────────────┐        ┌──────────────────────────────────────────────┐
│  React SPA (Vite)   │  HTTPS │              Python Backend (FastAPI)        │
│  TanStack Query     ├────────┤  ┌────────────┐   ┌──────────────────────┐    │
│  Recharts/ECharts   │  JSON  │  │ REST API   │──▶│ Service layer        │    │
│  TanStack Virtual   │        │  │ /api/v1/*  │   │ (ranking, company,   │    │
└─────────────────────┘        │  └────────────┘   │  news, narrative)    │    │
                               │  ┌────────────┐   └──────────┬───────────┘    │
        Scheduled jobs ───────▶│  │ Ingestion  │◀──┐           ▼                │
        (APScheduler / cron)   │  │ workers    │   │   ┌──────────────────┐    │
                               │  └─────┬──────┘   │   │ Scoring engine   │    │
                               │        ▼          │   │ pillars + agg    │    │
                               │  ┌──────────────────────┐ └────────┬───────┘    │
                               │  │ ProviderChain        │          ▼            │
                               │  │yfinance│Finnhub│EDGAR│FMP│  ┌──────────────┐    │
                               │  └──────────────────────┘   │ PostgreSQL   │    │
                               │  ┌──────────────────────┐   └──────────────┘    │
                               │  │ NLP service          │──▶ optional: Redis,  │
                               │  │ FinBERT + ABSA +     │    model registry    │
                               │  │ rule-based narrative │                      │
                               │  └──────────────────────┘                      │
                               └──────────────────────────────────────────────┘
```

### 7.2 Backend (Python 3.12, FastAPI)

**Modules**

```
backend/
  app/
    api/            # routers: ranking, company (+detail/analysis), sentiment (news), compare, portfolio, admin
    portfolio/      # MPT optimizer (scipy SLSQP), Ledoit-Wolf covariance, frontier, risk decomposition
    scoring/        # pillar implementations, normalization, aggregation, runner, backtest harness
    ml/             # feature builder, training pipeline, inference, SHAP, model registry, drift monitoring
    nlp/            # sentiment (FinBERT), ABSA, aggregation, narrative engine, NIM polish, scoring worker
    ingestion/      # provider interface + implementations (yfinance, Finnhub, EDGAR, FRED),
                    # provider chain, rate limiter, contract tests
    sync/           # per-domain sync jobs (prices, fundamentals, statements, news, analysts, ...)
    seeds/          # universe seed (EDGAR + index constituents)
    db/             # SQLAlchemy models, migrations (Alembic)
    core/           # config (pydantic-settings), logging, errors (RFC 7807), scheduler
  tests/            # unit + api (pytest), golden-file tests for scoring
  scripts/          # backfill, backtest CLI, seed universe
```

**Key decisions**

- **FastAPI + Pydantic v2**: typed request/response schemas; OpenAPI docs for free.
- **SQLAlchemy 2.0 + Alembic** for Postgres; JSONB for flexible provider payloads with typed extraction at the service layer.
- **APScheduler + Postgres-backed job queue** for scheduled/parallel ingestion in v1 (decision per §5.3: the ~4 h free-tier refresh budget does not need a distributed worker pool, and this removes two services from the deployment). **Celery + Redis** is the documented scale-up path if refresh times or concurrency outgrow a single node — the job interface is identical, so the swap is contained to `core/scheduler`.
- **scikit-learn** (Random Forest reference model), **LightGBM** (challenger), **shap** for explanations; a simple `models/` directory with versioned artifacts + metadata serves as the model registry in v1 (mlflow is unnecessary overhead at this scale).
- **scipy** `SLSQP` for the mean-variance QP in the Portfolio Builder (§4.4) — no extra dependency at N≤50; **scikit-learn** `LedoitWolf` for covariance shrinkage.
- **Transformers** (`ProsusAI/finbert`) for document sentiment; ABSA via zero-shot NLI (`facebook/bart-large-mnli`) or LLM extraction behind the same interface so the implementation can swap.
- **Rule-based narrative engine** (`nlp/narrative.py`): template + conditional-rule library over structured data — deterministic, golden-file tested, zero external dependency. Optional **NVIDIA NIM client** (`nlp/nim_client.py` + `nlp/nim_polish.py`) behind `NARRATIVE_LLM_ENABLED` (default off; key via `NIM_API_KEY` env): free build.nvidia.com key, rate-limited, strict grounding (numbers must exist in the payload), automatic fallback to the rule-based text on any failure. No OpenAI/Azure dependency anywhere.
- **Error contract:** all exceptions map to RFC 7807 `problem+json` responses via FastAPI exception handlers (user-safe `detail`, machine-readable `type`, no internals); `X-Correlation-ID` middleware ties every response to its structured log line (§4.8).

**API surface (v1, REST, `/api/v1`)**

```
GET  /healthz                             → liveness (no auth, no DB)
GET  /universe?index=sp500|europe|all&tickers=A,B,C
                                          → tickers + metadata; tickers= filters to an
                                            explicit list (powers the watchlist universe, F12)
GET  /ranking?universe=&sector=&min_score=&sort=&page=&page_size=
                                          → ranked rows (score, pillars, freshness)
GET  /company/{ticker}                    → profile, fundamentals, price meta
GET  /company/{ticker}/prices?range=1y    → OHLCV series
GET  /company/{ticker}/news?limit=&window=→ news + sentiment + aspects
GET  /company/{ticker}/sentiment-series?window=90d → daily sentiment aggregates
GET  /company/{ticker}/analysts           → consensus, distribution, targets
GET  /company/{ticker}/intrinsic-value    → Graham V, margin of safety, inputs (§6.6)
GET  /company/{ticker}/executives         → officers + insider tx summary
GET  /company/{ticker}/peers              → peer tickers + their composite scores
GET  /company/{ticker}/score-breakdown    → pillar inputs, percentiles, model outputs
GET  /company/{ticker}/analysis           → short/long-term structured analysis + narrative
POST /portfolio/optimize                  → params → weights, metrics, frontier, explanation payload
GET  /portfolio                           → list of saved portfolios (landing state, §4.4)
GET  /portfolio/{id}                      → saved portfolio + holdings + metrics
GET  /portfolio/{id}/frontier             → efficient frontier points
GET  /compare?tickers=A,B,C               → side-by-side metrics for 2–4 tickers (F17)
POST /admin/refresh?scope=prices|fundamentals|news|scores   → trigger job (auth)
GET  /admin/health                        → provider health, job status, freshness
GET  /admin/providers                     → per-provider/domain status, contract-test
                                             results, circuit-breaker state (§5.1.2)
POST /admin/providers/{name}/test         → run contract test for one provider (auth)
```

Pagination + filtering server-side; ETag caching on ranking responses.

### 7.3 Frontend (React 19 + TypeScript, Vite, HeroUI v3)

```
frontend/
  src/
    api/            # typed client generated from OpenAPI (orval/openapi-typescript)
    pages/          # DashboardPage, CompanyPage, PortfolioBuilderPage, ComparePage
    components/     # RankingTable, PillarBar, ScoreBadge, PriceChart,
                    # NewsFeedItem, SentimentTimeChart, AnalystPanel,
                    # ExecutivesPanel, ScoreBreakdown, AnalysisTabs, ModelVotes,
                    # CompareTable, PeerPanel, ConfidenceBadge, RiskBandChip,
                    # HowToRead (shared help popover),
                    # charts/: ChartCard, ChartSkeleton, ChartErrorBoundary,
                    #   DataTableFallback (shared chart kit, §4.5.1)
                    # errors/: ErrorState, PanelErrorCard, ToastProvider (§4.8)
                    # PortfolioWizard, AllocationTable, FrontierChart,
                    # RiskContributionChart, CorrelationHeatmap, SectorDonut
    hooks/          # useRanking, useCompany, useNews, usePortfolio, useCompare
                    # (TanStack Query)
    stores/         # filters (zustand), watchlist, portfolio params
    theme/          # HeroUI provider + theme tokens (dark/light)
```

- **HeroUI** (formerly NextUI) as the component system on its Tailwind foundation — mandated for all views, see §4.5; **Recharts** as the single chart library behind the shared chart kit (§4.5.1); **TanStack Query** for server state (caching, refetch-on-focus off for bulk data, built-in retry semantics for idempotent GETs); **TanStack Virtual** for the ~3,100-row table.
- Route: `/` (dashboard — the Watchlist nav item deep-links to `/?universe=watchlist`, no separate page), `/company/:ticker` (company dashboard), `/portfolio` (builder + results), `/compare?tickers=A,B,C` (Compare view). Deep-linkable filters in query params.
- Accessibility: WCAG AA contrast; sentiment never encoded by color alone.

### 7.4 Narrative generation (rule-based first, optional free LLM)

**Default: deterministic rule-based narratives.** The primary narrative engine is a template + rules system that assembles text from the structured data already in the DB — no LLM, no API key, no cost, fully testable:

- Inputs: pillar scores + top features, model votes, fundamentals vs. sector medians, sentiment trend, analyst data, binding portfolio constraints.
- Engine: a library of sentence templates with conditional selection (e.g., "Quality is a clear strength — F-Score 8/9 vs. sector median 5"; "Valuation is the main concern: P/E 38.2 sits in the top decile of its sector"; "Risk is concentrated: Technology contributes 41% of portfolio volatility, and the 35% sector cap binds").
- Deterministic and unit-testable: same input → same output (golden-file tests, like scoring math).
- This satisfies the explanation contract (§4.3, §4.4) with zero external dependency — the app is fully functional offline.

**Optional enhancement: NVIDIA NIM (free tier, build.nvidia.com).** Behind a feature flag (`NARRATIVE_LLM_ENABLED`, default off), the rule-based draft can be polished by an LLM served via NVIDIA's free NIM API (e.g., a Llama/Mistral-class model with a free build.nvidia.com API key):

- Same strict grounding as before: the prompt contains only structured facts from our DB; the response is post-validated (numbers cited must exist in the grounding set, else the rule-based draft is shown).
- Free-tier aware: rate-limited client, nightly batch for top 100 only, graceful fallback to the rule-based text on any failure (429, timeout, schema violation).
- The UI always labels the source: "Rule-based analysis" vs. "AI-polished (NVIDIA NIM), not financial advice".
- Output schema unchanged: `{short_term, long_term, risks[], confidence}` — validated against JSON schema.

This keeps the product LLM-optional: shipping never depends on an external model, and the LLM is a polish layer, not a dependency.

### 7.5 Non-Functional Requirements

| Area | Requirement |
|------|-------------|
| Performance | Ranking endpoint p95 ≤ 2s cached / 5s cold; company page p95 ≤ 1.5s cached; ~3,100-row table virtualized at 60fps scroll |
| Scalability | Full refresh of ~3,100 tickers ≤ 4 h on the free-tier stack (§5.1.1); scoring run ≤ 10 min; portfolio optimization ≤ 5 s for N ≤ 50 |
| Reliability | Provider fallback chain; per-provider circuit breaker; jobs idempotent & resumable; partial-run isolation |
| Data quality | Schema validation on ingest; freshness per pillar; staleness flags; dedup on news |
| Security | **No auth in v1** (single-user, decision 2026-12-21): bind to localhost by default, `/admin/*` guarded by a shared no-op-ready dependency so an auth token can be added later without touching handlers; secrets via env; no PII stored; CORS locked to the frontend origin |
| Observability | Structured logs, job metrics (rows in/out, error rates), provider latency dashboard |
| Compliance | Prominent disclaimer on every page footer + analysis sections; "not financial advice" on AI content; source attribution on all data panels |
| Deployability | **Podman** containers (rootless, daemonless — preferred over Docker; decision 2026-12-21): `podman-compose` or Quadlet units for api, worker, postgres, frontend; single-VM or workstation deploy target; `.env` config |

---

## 8. ML & NLP Detail

### 8.1 Training Data & Feature Store

- History: daily prices for all tracked tickers (≥ 10 years where available), quarterly/annual statements with filing-date alignment, point-in-time fundamentals snapshots going forward (v1 uses current-membership universe; documented survivorship caveat).
- Feature builder emits a versioned feature matrix (`feature_set_version`), stored with each `model_output` for reproducibility.

### 8.2 Model Lifecycle

1. **Train** (offline, scheduled quarterly or on demand): walk-forward CV → metrics report → register artifact if AUC improves ≥ 2pts over incumbent.
2. **Evaluate**: per-fold AUC/accuracy; decile spread of predicted probability; calibration curve.
3. **Serve**: batch inference during scoring runs (not real-time); model version recorded per output.
4. **Monitor**: drift checks (feature distribution PSI vs. training), prediction distribution shift; alert on PSI > 0.2.

### 8.3 Sentiment Models

- Document: FinBERT (financial-domain) → softmax over {positive, negative, neutral} → score = P(pos) − P(neg).
- ABSA v1: zero-shot NLI over the aspect taxonomy with aspect-specific hypotheses; v2 option: fine-tuned token-pair ABSA model; v3 option: LLM extraction with schema validation. Interface identical (`score_aspects(text) -> list[AspectScore]`).
- Dedup: near-duplicate headline clustering (hash + embedding cosine > 0.92) so syndicated copies don't triple-count sentiment.

---

## 9. Milestones & Delivery Plan

| Phase | Scope | Exit criteria |
|-------|-------|---------------|
| **P0 — Foundations** (wk 1–2) | Repo scaffold (FastAPI + React), Postgres schema + migrations, provider interface + yfinance + Finnhub + EDGAR implementations, universe seed from EDGAR files + Euro Stoxx 50 / DAX lists, Podman dev environment | `GET /universe` returns S&P 500 + European names; prices sync for 50 tickers; contract tests green for 3 providers; `podman-compose up` runs the stack |
| **P1 — Data plane** (wk 3–4) | Full ingestion jobs (prices, fundamentals, EDGAR statements, analysts, news incl. European yfinance path, executives, earnings calendar, FX rates), provider chain + fallback + canaries, refresh log | ~3,100-ticker nightly sync green within 4 h budget (§5.1.1); freshness dashboard |
| **P2 — Scoring v1** (wk 5–6) | Value/Quality/Graham/Analyst pillars, composite aggregation, ranking API + ranked table UI | Dashboard renders ranked S&P 500 with 4 pillars |
| **P3 — ML pillar** (wk 7–8) | Feature builder, walk-forward training, RF + GBDT models, batch inference, SHAP explanations | ML pillar live; validation report (AUC, decile spread) committed |
| **P4 — News NLP** (wk 9–10) | FinBERT sentiment, ABSA, dedup, sentiment time series, news feed UI with color coding | ≥ 90% news scored with aspects; company news panel live |
| **P5 — Company dashboard** (wk 11–12) | All company sections (fundamentals, price chart, analysts, executives, peers, score breakdown, model votes), data-gap N/A states, watchlist | Company page complete for any ticker in universe |
| **P6 — Narratives, portfolio & polish** (wk 13–14) | Rule-based narrative engine + optional NVIDIA NIM polish (§7.4), short/long-term analysis tabs, MPT Portfolio Builder (§4.4): wizard, optimizer, frontier chart, explanation panel; Compare view (F17); app shell, onboarding & "how to read" help; CSV export, themes, disclaimer audit | End-to-end demo incl. a saved Balanced 15-stock portfolio with full explanation; usability check against §2.3 UX metrics; docs; Podman compose stack runs the full app |

---

## 10. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Yahoo Finance endpoints break/change (known issue from original tool; yfinance currently has broken analyst and quarterly-financials endpoints — §5.1.3) | Data outage | ProviderChain with multiple providers; nightly contract tests (§5.1.2); response validation against error-as-data (§5.3); cached last-good data with staleness flags |
| Rate limiting at free data sources | Slow/incomplete refresh | Token-bucket limiter sized to documented limits (§5.1.1); chunked schedules; incremental syncs; EDGAR bulk downloads instead of per-ticker calls; optional paid provider keys |
| Free-tier licensing drift (Finnhub/yfinance terms change) | Forced re-architecture | Provider abstraction isolates vendors behind one interface; licensing tracked in §5.1.4; paid FMP tier is a drop-in replacement |
| Survivorship/look-ahead bias in ML training | Overstated model quality | Point-in-time feature discipline, walk-forward CV, honest validation harness, documented limitations |
| Sentiment models misread financial text | Wrong pillar signal | Financial-domain model (FinBERT), aspect-level review, neutral band, low-coverage flag instead of fabricated scores |
| Narrative overreach (rule-based text reads more confident than the data warrants) | Misleading content | Templates use hedged phrasing ("model estimates", "historically"); numbers injected only from the grounding payload; golden-file tests pin template output; visible "not financial advice" tag; optional NIM polish validated against the same payload before display |
| Correlated pillars over-concentrate the ranking | Misleading composite | Backtest harness with IC/decile analysis; weight presets; show pillar decomposition so users can discount |
| ~3,100-ticker UI performance | Janky table | Virtualization, server-side pagination/filtering, ETag caching |
| Free analyst data coverage gaps | Missing pillar | Re-normalization over available pillars; breadth flags; graceful degradation of the Analysts pillar (§6.5); optional paid provider |
| Cross-source data conflicts (e.g., yfinance vs EDGAR fundamentals disagree) | Inconsistent scores shown to user | Single canonical source per domain (§5.1 table); provenance stored per row; reconciliation check in scoring run flags >5% divergence between sources for the same metric |
| MPT optimizer instability (noisy μ/Σ → extreme or meaningless weights) | Portfolio looks precise but is estimation-error-driven | Ledoit–Wolf shrinkage; weight caps + sector caps; N ≤ 50; score-implied return blending; mandatory caveats block and risk-contribution disclosure (§4.4) |
| Users over-trust scores (automation bias) | Decisions anchored on a single number | Confidence badges (pillar coverage), "how to read" help everywhere, model disagreement shown, mandatory caveats, risk band on the first screen (design principles §3.1) |

---

## 11. Decisions Log

All previously open questions were decided on 2026-12-21. Recorded here so implementation has no ambiguity:

| # | Decision | Choice | Consequence in this doc |
|---|----------|--------|--------------------------|
| 1 | Paid data provider | **Free tier only** | §5.1.1 refresh budget 4 h; FMP documented as future upgrade path only |
| 2 | LLM for narratives | **Rule-based by default; optional free NVIDIA NIM** (build.nvidia.com) behind a feature flag | §7.4 rewritten: deterministic template engine is the primary path; NIM is polish-only, rate-limited, fallback-safe |
| 3 | Auth | **None in v1** | §7.5 security row: localhost binding, auth-ready `/admin` dependency, no user accounts |
| 4 | Universe | **Nasdaq + NYSE + AMEX screen + Euro Stoxx 50 + DAX** (US + European large caps, ~3,100 names) | §5.1.5 added: per-domain European sourcing paths, reporting-currency column, FX display conversion, currency-aware liquidity floor; non-goals updated (FX trading still out of scope) |
| 5 | News history depth | **1 year backfill** (90 days is the minimum viable window) | §5.3 job 4: one-time Finnhub backfill for US names; GDELT remains the longer-history fallback |
| 6 | Backtest UI | **CLI only** (permanent for v1) | §2.2 non-goal made unconditional; validation harness stays a script |
| 7 | Risk-profile calibration | **Keep reasonable defaults** (γ = 8/4/2/1, target vols 10/15/20%) | §4.4 tables unchanged; recalibration possible later via the backtest harness |
| 8 | Deployment | **Podman** (rootless, daemonless), installed as part of setup | §7.5 deployability row; P0 exit criterion includes `podman-compose up` running the stack |

---

## 12. Appendix

### 12.1 Glossary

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

### 12.2 References

1. Milosevic, N. (2016). *Equity forecast: Predicting long term stock price movement using machine learning.* arXiv:1603.00751. Journal of Economics Library 3(2), 288–294.
2. Original FinAnalyzer implementation (Java): https://github.com/nikolamilosevic86/FinAnalyzer — 8-indicator Random Forest ("Buy" if ≥10% growth predicted over 1 year, ~71% reported in tool), Yahoo Finance data + RSS news (now broken).
3. Piotroski, J. (2002). *Value Investing: The Use of Historical Financial Statement Information to Separate Winners from Losers.*
4. Graham, B. (1949; rev. 1962/1974). *The Intelligent Investor* — revised intrinsic-value formula V = [EPS × (8.5 + 2g) × 4.4] / Y (§6.6).
5. Markowitz, H. (1952). *Portfolio Selection.* The Journal of Finance 7(1), 77–91 — foundation of the Portfolio Builder (§4.4).
6. Ledoit, O. & Wolf, M. (2004). *A well-conditioned estimator for large-dimensional covariance matrices.*
7. Altman, E. (1968). *Financial Ratios, Discriminant Analysis and the Prediction of Corporate Bankruptcy.*
8. Fama, E. & French, K. (1993, 2015). *Common risk factors…* / *A five-factor asset pricing model.*
9. Jegadeesh, N. & Titman, S. (1993). *Returns to Buying Winners and Selling Losers.*
10. Novy-Marx, R. (2013). *The other side of value: The gross profitability premium.*
11. Blitz, D. & van Vliet, P. (2007). *The Volatility Effect.*
12. Arnott, Harvey, et al. (2019). *Alice's Adventures in Factorland* — factor-mining/crowding critique motivating our validation harness.
13. SEC EDGAR data APIs & fair-access policy: https://www.sec.gov/os/accessing-edgar-data (10 req/s, declared User-Agent, nightly bulk `companyfacts.zip` / `submissions.zip`).
14. Finnhub API documentation & free-tier limits: https://finnhub.io/docs/api (60 calls/min; per-endpoint free/premium coverage).
15. yfinance documentation & issue tracker: https://ranaroussi.github.io/yfinance/ (research/personal-use license; known broken endpoints tracked in §5.1.3).
16. FRED (Federal Reserve Economic Data) API — AAA corporate bond yield series: https://fred.stlouisfed.org/docs/api/fred/ (free API key; input to the Graham pillar, §6.6).

### 12.3 Disclaimer

The information produced by FinAnalyzer 2 does not constitute financial advice and is provided for general information and research purposes only. No warranty, express or implied, is given as to accuracy or completeness. The operators accept no liability for any loss or damage arising from use of the software or its outputs. Model outputs are probabilistic, may be wrong, and historical performance does not guarantee future results.
