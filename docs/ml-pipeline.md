# ML & NLP Pipeline

← [Documentation index](index.md) · Related: [Ranking methodology](methodology.md) · [Architecture](architecture.md)

This document details the machine-learning and natural-language-processing machinery: the ML model (data, features, label, validation, quality gate, results, limitations), sentiment models, and the narrative engine.

## 1. The ML model in one paragraph

The ML pillar is a **Random Forest** that estimates, for every company, the probability that its **total return over the next 12 months is at least 10%**. This is the label and the model family of Milosevic (2016, [arXiv:1603.00751](https://arxiv.org/abs/1603.00751)). It is trained on **monthly point-in-time snapshots since 2010**. Each snapshot uses only what the market could know on that date: SEC filings already published, prices up to that day, and index membership on that day. It is validated **walk-forward with a 12-month embargo**, so every reported number is out-of-sample. Code: `app/ml/features.py` (features), `app/ml/train.py` (validation), `app/ml/registry.py` (quality gate), `app/ml/history.py` (data), `app/ml/job.py` (orchestration), `app/ml/infer.py` (scoring and SHAP).

## 2. Training data (features-v2)

| Store | What | Source | Why it exists |
|---|---|---|---|
| `ml_fundamental` | Every annual 10-K fact **as first reported**, with the **original filing date** (`filed_on`) | SEC EDGAR `companyfacts`, all years | The statement store keeps the *latest restated* value and the *latest* filing date. Training on that leaks later corrections into older rows and hides most history (a 2022 fact re-filed in 2025 looks unknown until 2025) |
| `ml_price_monthly` | Monthly close, total-return close, high and cash dividends since listing | Yahoo chart (`interval=1mo`, explicit `period1=1990-01-01`; `range=max` silently returns 3-month bars for long histories, so non-monthly responses are rejected) | Long history in one small request per ticker; daily bars extend the newest months |
| `split_event` | Split date and ratio | Same Yahoo call (`events=split`) | Puts as-reported share counts and today's split-adjusted prices on one share basis per date |
| `company.sp500_added` | S&P 500 entry date | Wikipedia constituents table ("Date added") | Point-in-time index membership (see §4) |

The data is downloaded by the **history** stage of the pipeline. The dashboard's **Initialize ML model** run refreshes it for every ticker. **Refresh all data** refreshes only tickers whose history is missing or ends before last month, which picks up new completed months and new splits. The running month is never stored as a monthly bar, because it is priced mid-month; daily prices cover it. Concepts and their us-gaap priority lists are in `ML_FLOW_CONCEPTS` / `ML_INSTANT_CONCEPTS` (`app/ingestion/edgar.py`). The canonical concept wins over an alias, then the earliest filing wins. European names have no SEC filings, so they fall back to the statement store, with a filing date of period end + 90 days. They get a score but are **never trained on**.

### Point-in-time rules (one row = one ticker × one month-end `t`)

1. **Facts:** a fact is visible only if `filed_on ≤ t`. A fiscal year that ended more than 550 days before `t` is stale and ignored.
2. **Share counts:** the cover-page count (≤ 500 days old), else the 10-K weighted-average diluted shares. Either is moved to `t`'s share basis with the splits between its date and `t`.
3. **Per-share values** (price, EPS, book value per share) are on `t`'s share basis. Stored prices are split-adjusted to *today*, so they are multiplied by the splits after `t`. Without this, a later split makes a stock look "cheap per share" years earlier. In our study this was a real leak.
4. **Missing stays missing:** no value is ever filled with 0 (it would read as "no earnings"). The Random Forest routes missing values natively, and SHAP handles them.
5. **Today's row** is dated today, uses the newest bar (daily prices extend the monthly series) and is scored only if that bar is ≤ 45 days old.

## 3. Features (34)

The 8 paper features come first (an identifiable subset), then extensions from the asset-pricing literature. Definitions are in `app/ml/features.py`. All ratios are decimal fractions.

| Group | Features |
|---|---|
| **Paper (Milosevic 2016)** | `market_cap_log`, `book_value_per_share`, `dividend_yield` (trailing-12-month cash ÷ price), `eps`, `pe_ratio`, `pb_ratio`, `ps_ratio`, `price_log` |
| Value | `earnings_yield`, `book_to_market`, `sales_yield`, `cf_yield` (operating cash flow ÷ market cap), `fcf_yield` ((OCF − capex) ÷ market cap) |
| Quality / profitability | `roe`, `roa`, `gross_margin`, `op_margin`, `gp_assets` (gross profit ÷ assets, Novy-Marx), `accruals` ((net income − OCF) ÷ assets, Sloan) |
| Financial health | `leverage` (liabilities ÷ assets), `current_ratio`, `altman_z` |
| Growth / investment | `rev_growth`, `ni_growth`, `asset_growth`, `share_issuance` (change in diluted shares), `roa_change`, `rnd_sales` |
| Momentum / risk | `mom_12_1` (12-month return skipping the latest month), `mom_6`, `mom_1` (short-term reversal), `ret_36_12` (long-term reversal), `vol_12` (annualised monthly volatility), `dist_52w_high` |

Version `features-v2` is stored with every model artifact and output row. A prediction is only valid for the feature definition it was trained on. v1 had year-end-only rows, restated facts, a split leak and NaN → 0, and has been retired.

## 4. Label and training population

- **Label:** `y = 1` if the total return (dividends included) from month-end `t` to month-end `t + 12` is ≥ 10%. A row without the bar exactly 12 months later has no label.
- **Training population (survivorship handling):** only rows whose company was **already an S&P 500 member at `t`** (`sp500_added ≤ t`) and that have first-reported SEC facts. Training on today's members over their whole past teaches the model that "companies that later joined the index" did well. That is the biggest source of optimistic backtests. The limitation that remains is that companies that *left* the index are absent; the free constituents list has no leavers' history. About 30k labelled rows result for the core universe.
- **Scoring population:** every company in the analysis scope with a recent price, including Nasdaq-100 and European names.

## 5. Model and validation protocol

- **Model:** `RandomForestClassifier` with 300 trees, `min_samples_leaf` = 50 (10% of the rows for tiny sets), `max_features` = 0.33 and `class_weight="balanced"`. Stock returns are mostly noise. Leaves of a few rows (the v1 default, 5) fit that noise, while leaves of 250–3,000 rows under-fit. In the sweep on the live panel, 20–50 validated best. Gradient boosting (scikit-learn HistGradientBoosting) reached a similar AUC (0.529–0.535), as did an RF+GBM ensemble (0.533). That difference is within year-to-year noise, so the Random Forest is kept as the paper's method. Cross-sectional rank transforms and neutral-fill imputation were worse (`docs/decisions.md` #18).
- **Walk-forward:** one fold per test year with an expanding window. The **12-month embargo** means the newest training rows are dated December of year *T − 2*, because their labels end before year *T* starts. Random k-fold CV is never used: it leaks the future. That is the most likely reason the paper's 76.5% accuracy cannot be reproduced.
- **Metrics per test year:**
  - **Within-month AUC:** stocks are ranked against each other on the same date, and the result is averaged over the year's months. A pooled AUC would partly reward guessing which months were good for the whole market.
  - **Top-minus-bottom decile spread:** the mean 12-month return of the model's top 10% minus its bottom 10%.
  - Accuracy, precision and recall at 0.5.
- **Final model:** refit on every training row, then scores today's rows. SHAP (TreeExplainer) gives the top 5 contributions per company.

## 6. Quality gate (decision 18)

The model is used by default only when **all three** hold over the test years:

| Criterion | Threshold | Why |
|---|---|---|
| Mean within-month AUC | ≥ 0.53 | Clearly above a coin flip (0.50) for a cross-sectional 1-year model |
| Years better than a coin flip | ≥ 70% | Skill must be consistent, not one lucky year |
| Top-vs-bottom 10% spread | > 0 | The ranking must be economically useful |

The design's original 0.65 target came from the paper's random-split results. Honest point-in-time models of one-year stock returns reach roughly 0.52–0.57 in the literature and in our study. A 0.65 gate could only be passed by a leaking model. Below the gate the model is still trained and reported (`below_gate`); the user can opt in with **Use it anyway**.

## 7. Measured results (core universe, test years 2014–2025)

| Setup | Mean AUC | Years > 0.5 | Top − bottom decile |
|---|---|---|---|
| v1 pipeline (year-end rows, restated facts, NaN → 0) | 6–360 rows/year: too few to validate | — | — |
| Offline study, **today's members** (survivorship) | 0.566 | 11/12 | +30 pts |
| Offline study, + split leak fixed | 0.537 | 10/12 | +10 pts |
| **Live v2 (69k point-in-time rows, 34 features, RF leaf 50)** | **0.531** | **8/12** | **+7.9 pts** |
| Live v2, RF leaf 500 | 0.523 | 7/12 | +7.1 pts |
| Live v2, paper's 8 features only | 0.519 | 7/12 | +5.1 pts |

Live per-year AUC (2014 → 2025): 0.52, 0.50, 0.58, 0.55, 0.50, 0.50, 0.65, 0.47, 0.56, 0.52, 0.49, 0.53. The strongest features by importance are size, share issuance, net-income and revenue growth, current ratio, accruals and leverage. The live panel has more rows than the offline study: it covers every S&P 500 member and fixes Yahoo's silent 3-month bars for long histories. Its score sits right at the gate. In the current run, 2018 scored 0.4998, so 8/12 = 67% of years beat a coin flip and the model is `below_gate` by one year. A retrain with new data can land on either side. The gate was not loosened to let it pass, and hyper-parameters were not re-tuned on the test years.

Single factors on the clean panel are all within ±0.04 AUC of 0.5. The model's edge comes from combining many weak signals. What to expect: the model ranks stocks only slightly better than chance. Its top decile has historically returned several points more per year than its bottom decile, with large year-to-year variation (some years are below 0.5). It is one pillar of six (25% weight), not a stand-alone signal. The live report on the dashboard shows the exact numbers of the current model.

## 8. Lifecycle and retraining

1. **Initialize** (dashboard): universe → prices → statements → ratios → **history** (full re-download) → **train** → one ranking.
2. **Nightly** `ml_scoring` (02:00): retrains from the stored clean history with the same rules. A full refresh tops up missing or stale history. An ML run re-reads the S&P 500 list when no member has an entry date yet (the first run after the upgrade).
3. **Report:** every attempt is stored in `ml_training_run`. It records the gate criteria, per-year AUC and spread, positive rate, feature importances, the label and the training population. `GET /api/v1/ml` serves it.
4. **Use or skip** is decided at read time (`app/ml/settings.py`): the user switch (default on) **and** the gate (or the override).
5. **Monitor:** feature PSI drift checks (`app/ml/drift.py`) alert at PSI > 0.2.

## 9. Limitations

- Companies that left the S&P 500 are missing from training: remaining survivorship bias, small but positive.
- First-reported facts start where XBRL starts (2009–2011), so the first years have fewer rows.
- European names are scored with a model trained on US data, from restated Yahoo statements with an assumed 90-day filing lag.
- Yahoo endpoints are unofficial, and split and dividend history can occasionally be wrong.
- The model predicts an absolute threshold (≥ 10%), so in strong bull years most stocks are positive. Rankings are percentiles of the probability, so only the order matters for the pillar score.

## 10. Sentiment models

- **Document:** FinBERT (financial-domain, `ProsusAI/finbert`) → softmax over {positive, negative, neutral} → score = P(pos) − P(neg).
- **ABSA v1:** zero-shot NLI over the aspect taxonomy with aspect-specific hypotheses; v2 option: fine-tuned token-pair ABSA model; v3 option: LLM extraction with schema validation. Interface identical (`score_aspects(text) -> list[AspectScore]`).
- **Dedup:** near-duplicate headline clustering (hash + embedding cosine > 0.92) so syndicated copies don't triple-count sentiment.

**Pipeline quality gate:** ≥ 90% of scored news items have both document sentiment and ≥ 1 aspect score.

## 11. Narrative generation (rule-based first, optional free LLM)

### 11.1 Default: deterministic rule-based narratives

The primary narrative engine is a template + rules system that assembles text from the structured data already in the DB — no LLM, no API key, no cost, fully testable:

- **Inputs:** pillar scores + top features, model votes, fundamentals vs. sector medians, sentiment trend, analyst data, binding portfolio constraints.
- **Engine:** a library of sentence templates with conditional selection (e.g., "Quality is a clear strength — F-Score 8/9 vs. sector median 5"; "Valuation is the main concern: P/E 38.2 sits in the top decile of its sector"; "Risk is concentrated: Technology contributes 41% of portfolio volatility, and the 35% sector cap binds").
- **Deterministic and unit-testable:** same input → same output (golden-file tests, like scoring math).
- This satisfies the explanation contract with zero external dependency — the app is fully functional offline.

### 11.2 Optional enhancement: NVIDIA NIM (free tier, build.nvidia.com)

Behind a feature flag (`NARRATIVE_LLM_ENABLED`, default off), the rule-based draft can be polished by an LLM served via NVIDIA's free NIM API (a Llama/Mistral-class model with a free build.nvidia.com API key, set via `NIM_API_KEY`):

- Same strict grounding as before: the prompt contains only structured facts from our DB; the response is post-validated (numbers cited must exist in the grounding set, else the rule-based draft is shown).
- Free-tier aware: rate-limited client, nightly batch for top 100 only, graceful fallback to the rule-based text on any failure (429, timeout, schema violation).
- The UI always labels the source: "Rule-based analysis" vs. "AI-polished (NVIDIA NIM), not financial advice".
- Output schema unchanged: `{short_term, long_term, risks[], confidence}` — validated against JSON schema.

This keeps the product LLM-optional: shipping never depends on an external model, and the LLM is a polish layer, not a dependency. **No OpenAI/Azure/Anthropic dependency anywhere.**

## 12. Tone & honesty rules

- Narratives use hedged phrasing ("model estimates", "historically") — never predictions or advice.
- Numbers injected only from the grounding payload; golden-file tests pin template output.
- Every AI-generated block carries a visible "AI-generated, not financial advice" tag and generation timestamp.

## 13. Related documents

- [Ranking methodology](methodology.md) — how model outputs become pillar scores
- [Data sources](data-sources.md) — where training data comes from
- [User guide](user-guide.md) — what the user sees of all this
