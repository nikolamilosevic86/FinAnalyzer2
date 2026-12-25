# ML & NLP Pipeline

← [Documentation index](index.md) · Related: [Ranking methodology](methodology.md) · [Architecture](architecture.md)

This document details the machine-learning and natural-language-processing machinery: the feature store, model lifecycle, drift monitoring, sentiment models, and the narrative engine.

## 1. Training data & feature store

- History: daily prices for all tracked tickers (≥ 10 years where available), quarterly/annual statements with filing-date alignment, point-in-time fundamentals snapshots going forward (v1 uses current-membership universe; documented survivorship caveat).
- Feature builder emits a versioned feature matrix (`feature_set_version`), stored with each `model_output` for reproducibility.

## 2. Model lifecycle

1. **Train** (offline, scheduled quarterly or on demand): walk-forward CV → metrics report → register artifact if AUC improves ≥ 2 pts over incumbent.
2. **Evaluate**: per-fold AUC/accuracy; decile spread of predicted probability; calibration curve.
3. **Serve**: batch inference during scoring runs (not real-time); model version recorded per output.
4. **Monitor**: drift checks (feature distribution PSI vs. training), prediction distribution shift; alert on PSI > 0.2.

**Quality gates** (from the success metrics): the Milosevic-style classifier must reach ≥ 0.65 **AUC** (primary gate) and ≥ 60% directional accuracy on out-of-sample walk-forward tests. Accuracy alone is misleading under class imbalance, so AUC is the binding metric.

### 2.1 Initialise, report and use-or-skip

`app/ml/job.py` builds a point-in-time panel from stored prices and statements (year-end feature dates, 1-year forward labels), validates a Random Forest with walk-forward folds, fits the final model and writes `model_output` rows for every scoreable company. Every attempt is recorded in `ml_training_run` with its validation report. Whether the outputs *count* is decided at read time by `app/ml/settings.py`: the user's switch must be on (default on) and the model must have passed the AUC gate (≥ 0.65), unless the user explicitly overrides the gate. A model that cannot be trained (too little history) is `skipped` with a reason and leaves earlier outputs untouched.

## 3. Sentiment models

- **Document:** FinBERT (financial-domain, `ProsusAI/finbert`) → softmax over {positive, negative, neutral} → score = P(pos) − P(neg).
- **ABSA v1:** zero-shot NLI over the aspect taxonomy with aspect-specific hypotheses; v2 option: fine-tuned token-pair ABSA model; v3 option: LLM extraction with schema validation. Interface identical (`score_aspects(text) -> list[AspectScore]`).
- **Dedup:** near-duplicate headline clustering (hash + embedding cosine > 0.92) so syndicated copies don't triple-count sentiment.

**Pipeline quality gate:** ≥ 90% of scored news items have both document sentiment and ≥ 1 aspect score.

## 4. Narrative generation (rule-based first, optional free LLM)

### 4.1 Default: deterministic rule-based narratives

The primary narrative engine is a template + rules system that assembles text from the structured data already in the DB — no LLM, no API key, no cost, fully testable:

- **Inputs:** pillar scores + top features, model votes, fundamentals vs. sector medians, sentiment trend, analyst data, binding portfolio constraints.
- **Engine:** a library of sentence templates with conditional selection (e.g., "Quality is a clear strength — F-Score 8/9 vs. sector median 5"; "Valuation is the main concern: P/E 38.2 sits in the top decile of its sector"; "Risk is concentrated: Technology contributes 41% of portfolio volatility, and the 35% sector cap binds").
- **Deterministic and unit-testable:** same input → same output (golden-file tests, like scoring math).
- This satisfies the explanation contract with zero external dependency — the app is fully functional offline.

### 4.2 Optional enhancement: NVIDIA NIM (free tier, build.nvidia.com)

Behind a feature flag (`NARRATIVE_LLM_ENABLED`, default off), the rule-based draft can be polished by an LLM served via NVIDIA's free NIM API (a Llama/Mistral-class model with a free build.nvidia.com API key, set via `NIM_API_KEY`):

- Same strict grounding as before: the prompt contains only structured facts from our DB; the response is post-validated (numbers cited must exist in the grounding set, else the rule-based draft is shown).
- Free-tier aware: rate-limited client, nightly batch for top 100 only, graceful fallback to the rule-based text on any failure (429, timeout, schema violation).
- The UI always labels the source: "Rule-based analysis" vs. "AI-polished (NVIDIA NIM), not financial advice".
- Output schema unchanged: `{short_term, long_term, risks[], confidence}` — validated against JSON schema.

This keeps the product LLM-optional: shipping never depends on an external model, and the LLM is a polish layer, not a dependency. **No OpenAI/Azure/Anthropic dependency anywhere.**

## 5. Tone & honesty rules

- Narratives use hedged phrasing ("model estimates", "historically") — never predictions or advice.
- Numbers injected only from the grounding payload; golden-file tests pin template output.
- Every AI-generated block carries a visible "AI-generated, not financial advice" tag and generation timestamp.

## 6. Related documents

- [Ranking methodology](methodology.md) — how model outputs become pillar scores
- [Data sources](data-sources.md) — where training data comes from
- [User guide](user-guide.md) — what the user sees of all this
