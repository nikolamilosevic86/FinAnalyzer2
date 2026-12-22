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

**Modernization for v1 (keeping the paper's spirit, fixing its weaknesses):**

- **Label:** `y = 1` if `adj_close(t+1y) / adj_close(t) − 1 ≥ 10%`, else `0` (adjusted closes handle splits/dividends; the original used raw Yahoo quotes).
- **Features:** the original 8 **plus** a documented extension set, because raw price/level features (price, market cap, book value) are non-stationary and sector-biased:
  - Sector-relative valuation z-scores: P/E, P/B, P/S, EV/EBITDA, PEG vs. sector median
  - Absolute valuation: **Graham margin of safety** — gives the classifier an intrinsic-value anchor, not just relative cheapness
  - Profitability & quality: ROE, ROA, gross margin, FCF margin
  - Growth: revenue growth YoY, EPS growth YoY
  - Momentum: 6m and 12m total return, distance from 52w high
  - Risk: annualized volatility (1y), Altman Z-Score
  - The 8 original features are retained (market cap and price log-transformed) so the paper's method remains an identifiable subset; an ablation flag lets the UI show "paper-strict" vs "extended" model outputs.
- **Model:** Random Forest (as in the paper) as the reference model, plus a gradient-boosted ensemble (LightGBM/XGBoost) as a challenger. Both are shown on the company page ("what the models said").
- **Training protocol:** walk-forward/expanding-window CV (train on years ≤ T, test on T+1), repeated across the history; class imbalance handled with class weights; hyperparameters via time-series-safe search. Report AUC, accuracy, precision/recall per fold. **No random k-fold CV** (leakage).
- **Point-in-time discipline:** features must be computed from data *as known at date t* (statement data lagged by filing delay — enabled by EDGAR `filed_at`; no survivorship-bias-free claim in v1 — documented limitation; universe history from current index membership is acceptable for v1 with a caveat).
- **Output:** `P(up ≥10% in 1y)` ∈ [0,1] per ticker → pillar score = percentile of probability across universe × 100. Also emitted: label (`BUY` if P ≥ 0.6, `HOLD` 0.4–0.6, `AVOID` < 0.4) and top-5 SHAP feature contributions for the explainability panel.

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
- **Pillar score:** blend of recency-weighted sentiment (50%), momentum (25%), aspect balance (15%), volume-anomaly penalty (10%). Companies with no recent news get a neutral 50 with a "low coverage" flag rather than a fake score.

## 6. Pillar 5 — Analyst Consensus

- Inputs: consensus rating (1–5), rating distribution skew (buys vs sells), mean target vs. spot (implied upside), target breadth (analyst count), 3-month rating-revision trend.
- **Data sourcing note:** rating distribution and its history come from Finnhub `/stock/recommendation` (free, stable); price targets come from yfinance `analyst_price_targets` (FMP fallback) because Finnhub's price-target endpoint is premium-only and yfinance's upgrades/downgrades feed is currently broken. If yfinance targets fail, the pillar degrades gracefully: consensus + revision trend still score, implied-upside component is dropped and weights re-normalized.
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
| g (expected growth) | yfinance `growth_estimates` (analyst 5y) | Capped to [−5%, +15%] — see guardrails |
| Y (AAA corporate bond yield) | **FRED** `AAA` series (free API key) | US names; European names use the same US AAA baseline (documented simplification — most EU large caps' discount context tracks global rates) |

**Guardrails** (the formula is famously sensitive to g and Y):

- `g` capped to [−5%, +15%] — analyst long-term growth estimates are routinely over-optimistic; uncapped 2g dominates the formula.
- `Y` floored at 4.4% (Graham's baseline) — in a zero-rate regime the formula would otherwise produce absurdly high valuations.
- EPS ≤ 0 → no Graham score (N/A with reason), not a negative-V artifact.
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
