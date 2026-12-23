/**
 * Typed API response shapes for the company endpoints (P5.1–P5.3).
 *
 * Mirrors the backend's Pydantic response models (app/api/company*.py) —
 * kept in sync manually until the OpenAPI codegen lands.
 */

/** Static company identity (GET /company/{ticker}). */
export interface CompanyProfile {
  ticker: string;
  name: string;
  exchange: string | null;
  sector: string | null;
  industry: string | null;
  currency: string;
  is_sp500: boolean;
  is_eurostoxx50: boolean;
  is_dax: boolean;
}

/** Latest price metadata for the page header. */
export interface PriceMeta {
  close: number | null;
  as_of: string | null;
  week_52_high: number | null;
  week_52_low: number | null;
  reason: string | null;
}

/** One fundamentals metric vs its sector median (§4.3.3). */
export interface MetricComparison {
  metric: string;
  value: number | null;
  sector_median: number | null;
  delta: number | null;
  delta_pct: number | null;
  reason: string | null;
}

/** Response envelope of GET /company/{ticker}. */
export interface CompanyResponse {
  profile: CompanyProfile;
  price: PriceMeta;
  fundamentals_as_of: string | null;
  fundamentals: MetricComparison[];
}

/** One daily OHLCV bar (GET /company/{ticker}/prices). */
export interface PriceBar {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  adj_close: number;
  volume: number;
}

/** Response envelope of GET /company/{ticker}/prices. */
export interface PricesResponse {
  ticker: string;
  bars: PriceBar[];
}

/** Response envelope of GET /company/{ticker}/analysts. */
export interface AnalystsResponse {
  consensus: string | null;
  mean_target: number | null;
  low_target: number | null;
  high_target: number | null;
  analyst_count: number | null;
  distribution: Record<string, number> | null;
  as_of: string | null;
  reason: string | null;
}

/** Response envelope of GET /company/{ticker}/intrinsic-value. */
export interface IntrinsicValueResponse {
  intrinsic_v: number | null;
  price: number | null;
  margin_of_safety: number | null;
  inputs: Record<string, number> | null;
  as_of: string | null;
  reason: string | null;
}

/** One company officer. */
export interface ExecutiveRow {
  name: string;
  title: string | null;
  age: number | null;
  since: number | null;
}

/** Six-month insider-transaction net (§4.3 section 7). */
export interface InsiderSummary {
  net_shares_6m: number;
  buys_6m: number;
  sells_6m: number;
}

/** Response envelope of GET /company/{ticker}/executives. */
export interface ExecutivesResponse {
  executives: ExecutiveRow[];
  insider_summary: InsiderSummary | null;
  reason: string | null;
}

/** One same-sector peer with its latest composite score. */
export interface PeerRow {
  ticker: string;
  name: string;
  score: number;
  grade: string;
  rank: number;
}

/** Response envelope of GET /company/{ticker}/peers. */
export interface PeersResponse {
  ticker: string;
  sector: string | null;
  peers: PeerRow[];
}

/** The composite score of one run. */
export interface CompositeSummary {
  score: number;
  grade: string;
  rank: number;
  /** ▲/▼ vs previous published run (positive = improved); null = first run. */
  rank_change: number | null;
  run_id: string;
  computed_at: string;
}

/** One pillar's score with its raw inputs (§4.3.3). */
export interface PillarBreakdown {
  pillar: string;
  normalized: number | null;
  weight: number | null;
  inputs: Record<string, unknown> | null;
  reason: string | null;
}

/** Response envelope of GET /company/{ticker}/score-breakdown. */
export interface ScoreBreakdownResponse {
  ticker: string;
  run_id: string | null;
  composite: CompositeSummary | null;
  pillars: PillarBreakdown[];
}

/** One upcoming earnings event. */
export interface EarningsEvent {
  earnings_date: string;
  eps_estimate: number | null;
  revenue_estimate: number | null;
  hour: string | null;
}

/** Current sentiment state (design §6.4 inputs). */
export interface SentimentSnapshot {
  recency_weighted: number;
  momentum: number | null;
  risk_flag: boolean;
  low_coverage: boolean;
  pillar_score: number;
  coverage_count: number;
}

/** Structured payload for the short-term analysis tab. */
export interface ShortTermAnalysis {
  upcoming_earnings: EarningsEvent[];
  sentiment_snapshot: SentimentSnapshot;
}

/** One ML model's vote for this ticker. */
export interface ModelVote {
  model_name: string;
  model_version: string;
  probability: number | null;
  label: string | null;
}

/** Structured payload for the long-term analysis tab. */
export interface LongTermAnalysis {
  model_votes: ModelVote[];
  composite: CompositeSummary | null;
  pillar_scores: Record<string, number>;
}

/** Response envelope of GET /company/{ticker}/analysis. */
export interface AnalysisResponse {
  ticker: string;
  short_term: ShortTermAnalysis;
  long_term: LongTermAnalysis;
}

/** The composite score of one run (compare view). */
export interface CompareComposite {
  score: number;
  grade: string;
  rank: number;
  rank_change: number | null;
}

/** One metric with its delta vs the group median (compare view). */
export interface CompareMetric {
  metric: string;
  value: number | null;
  group_median: number | null;
  delta: number | null;
  reason: string | null;
}

/** One company's side of the comparison. */
export interface CompareRow {
  ticker: string;
  name: string;
  sector: string | null;
  currency: string;
  composite: CompareComposite | null;
  pillars: Record<string, number>;
  metrics: CompareMetric[];
}

/** Response envelope of GET /compare. */
export interface CompareResponse {
  tickers: string[];
  rows: CompareRow[];
}

/** One annual statement period (GET /company/{ticker}/financials). */
export interface FinancialPeriod {
  /** Fiscal-year label, e.g. "FY2026". */
  period: string;
  period_end: string;
  filed_at: string | null;
  revenue: number | null;
  gross_profit: number | null;
  operating_income: number | null;
  net_income: number | null;
  eps_diluted: number | null;
  operating_cash_flow: number | null;
  total_assets: number | null;
  total_liabilities: number | null;
  stockholders_equity: number | null;
  shares_outstanding: number | null;
  /** Decimal fractions of revenue (0.488 = 48.8%). */
  gross_margin: number | null;
  operating_margin: number | null;
  net_margin: number | null;
  /** Net income ÷ stockholders' equity, decimal fraction. */
  roe: number | null;
}

/** Response envelope of GET /company/{ticker}/financials (newest-first). */
export interface FinancialsResponse {
  ticker: string;
  currency: string;
  source: string;
  periods: FinancialPeriod[];
  reason: string | null;
}
