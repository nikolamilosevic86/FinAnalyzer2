# Ranking Methodology

← [Documentation index](index.md) · Related: [ML & NLP pipeline](ml-pipeline.md) · [Glossary](glossary.md)

The composite score is a weighted aggregate of **six pillars**. Each pillar is normalized to 0–100 (cross-sectional percentile within the current universe unless noted), then combined. Weights are configurable and the UI always shows the decomposition.

## 1. Composite score & ranking

```
composite = w1·ML + w2·Value + w3·Quality + w4·Graham + w5·Sentiment + w6·Analysts
defaults: w = (0.25, 0.12, 0.22, 0.16, 0.13, 0.12)
```

- Weights configurable in admin settings; presets: `Balanced` (default), `Quality-tilt` (w3=0.32), `Value-tilt` (w2+w4=0.38 split evenly), `Sentiment-tilt` (w5=0.22).
- Missing pillar → re-normalize over available weights; if > 3 pillars missing, score is `N/A` and the row is greyed.
- **Grades:** A ≥ 80, B ≥ 65, C ≥ 50, D ≥ 35, E < 35.
- **Rank stability:** rank changes between runs surfaced with ▲/▼ arrows (needs a previous published run).
- **Validation harness (CLI):** for any weighting/model config, run the walk-forward backtest — at each rebalance date, form decile portfolios by composite score, hold 12 months, report decile spread, IC (information coefficient), hit rate vs. benchmark, **and per-pillar IC including the Graham pillar** (its standalone predictive power is measured, not assumed). This is how weights get tuned honestly (and it guards against the "aggregate of correlated signals" trap).

## 2. Pillar 1 — ML Long-Horizon Classifier (Milosevic method, modernized)

**Provenance.** Milosevic (2016), arXiv:1603.00751: a Random Forest trained on 8 per-company indicators to predict whether the share price will be **at least 10% higher one year later**; reported accuracy 76.5% (paper) / 71% (tool README). Original feature set:

1. Market Capitalization
2. Book Value
3. Dividend Yield
4. Earnings Per Share
5. P/E Ratio
6. Price/Book Ratio
7. Price/Sales Ratio
8. Current stock price

**Modernisation (features-v2, decision 18).** This keeps the paper's spirit and fixes its weaknesses. Full detail is in [ML pipeline §1–9](ml-pipeline.md).

- **Label:** `y = 1` if the 12-month total return (adjusted close, dividends included) is ≥ 10%, else `0`. This is the paper's label.
- **Features:** the original 8 (market cap and price log-transformed, per-share values on the share basis of the feature date), plus 26 extensions:
  - value yields (earnings, book, sales, cash flow, free cash flow);
  - quality (ROE, ROA, gross and operating margin, gross profit ÷ assets, accruals);
  - health (leverage, current ratio, Altman Z);
  - growth and investment (revenue, net income and asset growth, share issuance, ROA change, R&D ÷ sales);
  - momentum and risk (12-1, 6- and 1-month returns, 36-12-month reversal, volatility, distance from the 52-week high).

  Missing values stay missing and are never filled with 0.
- **Data:** monthly point-in-time snapshots since 2010. SEC facts are used *as first reported*, with their original filing date. Prices are monthly since listing, with split events.
- **Training population:** only companies that were already S&P 500 members on each date (survivorship handling).
- **Model:** Random Forest with 300 trees, leaves of at least 50 rows, a third of the features per split and balanced class weights. Gradient boosting reached a similar AUC; the forest is kept as the paper's method.
- **Validation:** walk-forward by test year, with an expanding window and a **12-month embargo** (training labels end before the test year starts). Metrics are the mean **within-month AUC** (stocks ranked against each other on the same date) and the top-minus-bottom decile return spread. **No random k-fold CV** (leakage).
- **Quality gate:** mean AUC ≥ 0.53, AUC above 0.5 in ≥ 70% of test years, and a positive mean top-vs-bottom spread. The original 0.65 target is not reachable without leakage. The paper's 76.5% accuracy came from random splits and a ~59% base rate. Live results: mean AUC 0.531, 8 of 12 test years better than a coin flip (one short of the gate), and a top-minus-bottom decile spread of +7.9 points per year (see ML pipeline §7).
- **Output:** `P(1-year return ≥ 10%)` ∈ [0,1] per ticker. The pillar score is the percentile of that probability across the universe × 100. Also emitted: a label (`BUY` if P ≥ 0.6, `HOLD` 0.4–0.6, `AVOID` < 0.4) and the top-5 SHAP feature contributions for the explainability panel. The ablation flag ("paper-strict" vs "extended") is kept for the company page.

## 3. Pillar 2 — Value

Cross-sectional value score from sector-relative ranks of: P/E (ttm & forward), P/B, P/S, EV/EBITDA, EV/FCF, dividend yield, PEG, shareholder yield. Sector-relative z-scores averaged (equal weight), inverted where lower-is-better, mapped to 0–100 percentile. Financials/REITs use sector-appropriate metric subsets.

## 4. Pillar 3 — Quality & Financial Health

- **Piotroski F-Score (0–9)** computed from statements: ROA>0, OCF>0, ΔROA>0, accruals (OCF>NI), Δleverage↓, Δcurrent ratio↑, no share issuance, Δgross margin↑, Δasset turnover↑.
- **Altman Z-Score** (bankruptcy risk; adapted for non-manufacturers where applicable).
- Profitability: ROE, ROA, ROIC, gross/operating margins (sector-relative).
- Pillar score = weighted blend (F-Score 40%, Z-Score 20%, profitability 40%), percentile-normalized.

## 5. Pillar 4 — News Sentiment & Aspect Sentiment

- **Document sentiment:** transformer classifier (FinBERT-class, `ProsusAI/finbert`) → score ∈ [−1, +1], label pos/neu/neg.
- **Aspect-based sentiment analysis (ABSA):** per-news aspects from a fixed financial taxonomy — `Earnings`, `Guidance`, `Product`, `Litigation/Regulatory`, `M&A`, `Management`, `Macro`, `Supply chain`, `Analyst action` — each with its own polarity. Implementation: zero-shot NLI or LLM-based extraction in v1 (simpler, no training data needed), upgradeable to a trained ABSA model later.
- **Company-level aggregation:**
  - Recency-weighted mean document sentiment (half-life 14 days).
  - Sentiment momentum: 7d mean − 30d mean (trend).
  - Aspect profile: per-aspect weighted means; litigation/regulatory negatives weighted higher (risk flag).
  - Volume anomaly: article-count z-score (sudden coverage spikes).
- **Dedup before aggregation:** near-duplicate headlines (syndicated copies of the same story across outlets) are clustered (URL normalization + title hash + embedding cosine > 0.92 via a small sentence-embedding model, `all-MiniLM-L6-v2`) and only one representative per cluster contributes to sentiment aggregates — otherwise syndication triple-counts a single event.
- **Pillar score:** blend of recency-weighted sentiment (50%), momentum (25%), aspect balance (15%), volume-anomaly penalty (10%; today's article count vs. the previous 30 calendar days, quiet days counted as 0, spread floored at one article/day). Companies with no recent news get a neutral 50 with a "low coverage" flag rather than a fake score.

## 6. Pillar 5 — Analyst Consensus

- Inputs: consensus rating (1–5), rating distribution skew (buys vs sells), mean target vs. spot (implied upside), target breadth (analyst count), 3-month rating-revision trend.
- **Data sourcing note:** the rating distribution, mean target and analyst count come from the analyst chain (Finnhub `/stock/recommendation` when keyed → Yahoo quoteSummary → yfinance); the daily sync stores one snapshot per day, and the revision trend compares the newest snapshot with the one ~3 months earlier (one snapshot per 30-day slot). The consensus label (strong buy … strong sell) is derived from the distribution's 1–5 mean when the provider gives none. If yfinance targets fail, the pillar degrades gracefully: consensus + revision trend still score, implied-upside component is dropped and weights re-normalized.
- Score = weighted blend (implied upside 40%, consensus 30%, revision trend 20%, breadth 10%), percentile-normalized. Low-breadth (<5 analysts) names flagged.

## 7. Pillar 6 — Intrinsic Value (Benjamin Graham's revised formula)

**Provenance.** Benjamin Graham's *revised* intrinsic-value formula (The Intelligent Investor, 1974 edition):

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
| EPS (ttm, diluted) | yfinance `info` / EDGAR XBRL | Reporting currency |
| g (expected growth) | Planned: an analyst 5-year growth estimate. **v1 has no free source wired, so g = 0 (zero-growth base) for every name** — conservative: growers look less undervalued | Capped to [−5%, +15%] — see guardrails |
| Y (AAA corporate bond yield) | **FRED** `AAA` series (free API key) | US names; European names use the same US AAA baseline (documented simplification — most EU large caps' discount context tracks global rates) |

**Guardrails** (the formula is famously sensitive to g and Y):

- `g` capped to [−5%, +15%] — analyst long-term growth estimates are routinely over-optimistic; uncapped 2g dominates the formula.
- `Y` floored at 4.4% (Graham's baseline) — in a zero-rate regime the formula would otherwise produce absurdly high valuations.
- EPS ≤ 0 → no Graham score (N/A with reason), not a negative-V artifact. A non-positive V (only possible when g < −4.25%) is also N/A.
- Margin of safety = (V − price) / V; displayed with the exact inputs so the user can audit the arithmetic.

## 8. Why these pillars (research grounding)

- **Factor investing literature:** value, quality, momentum, size, and low-volatility premia are the documented, persistent cross-sectional effects (Fama–French 3/5-factor; Jegadeesh–Titman momentum; Novy-Marx gross profitability; Blitz–van Vliet low-vol). Pillars 1–3 operationalize value/quality/momentum within a single-name ranking.
- **Piotroski (2002):** F-Score separates winners from losers among value stocks; high-F portfolios historically outperform.
- **Altman (1968):** Z-Score as distress risk control — a long-term ranking should down-weight bankruptcy-risky names.
- **News/sentiment:** news volume and tone lead price for event-driven names; ABSA adds granularity (a company can have positive product news and negative regulatory news — document-level polarity alone hides this).
- **Graham (1949/1962/1974):** the revised intrinsic-value formula provides an absolute-valuation anchor with an explicit margin of safety — the canonical value-investing discipline, and a deliberate counterweight to the purely relative Value pillar.
- **Milosevic (2016):** the ML pillar is the paper's direct contribution, retained as the flagship method per product intent.
- Known criticism (Arnott/Harvey factor-mining critique, crowding, transaction costs) is addressed by the validation harness and by showing raw inputs, not just scores.

## 9. Related documents

- [ML & NLP pipeline](ml-pipeline.md) — training data, model lifecycle, sentiment models
- [Data sources](data-sources.md) — where each input comes from
- [Glossary](glossary.md) — definitions of F-Score, IC, MoS, walk-forward CV, etc.
