/**
 * Typed API response shapes (P2.12).
 *
 * Mirrors the backend's Pydantic response models (design §7.2) — kept in
 * sync manually until the OpenAPI codegen lands.
 */

/** One ranked row of the dashboard (GET /api/v1/ranking). */
export interface RankingRow {
  ticker: string;
  name: string;
  sector: string | null;
  currency: string;
  /** Composite score 0–100; null while the company is not scored yet. */
  score: number | null;
  /** Letter grade; null while the company is not scored yet. */
  grade: string | null;
  /** Rank in the latest run; null while the company is not scored yet. */
  rank: number | null;
  /** ▲/▼ vs previous published run (positive = improved). */
  rankChange?: number | null;
  /** Per-pillar normalized 0–100 scores; absent keys are missing pillars. */
  pillars: Record<string, number>;
  /** Risk band from annualized volatility (design §4.2). */
  riskBand?: "Low" | "Moderate" | "High";
  /** Annualized 1y volatility, decimal fraction (0.28 = 28%). */
  annualizedVol?: number | null;
  /** Dividend yield, decimal fraction; null = N/A with reason. */
  dividendYield?: number | null;
  /** Latest close in the reporting currency; null = N/A. */
  price?: number | null;
  /** Latest close vs previous close, decimal fraction (0.012 = +1.2%). */
  change1d?: number | null;
  /** ISO date of the latest close; null = N/A. */
  priceDate?: string | null;
  /** False while the company has prices but no composite score yet. */
  scored?: boolean;
}

/** A ranking row that carries a composite score, grade and rank. */
export type ScoredRankingRow = RankingRow & {
  score: number;
  grade: string;
  rank: number;
};

/** Whether the row carries a composite score (unscored rows sort last). */
export function isScoredRow(row: RankingRow): row is ScoredRankingRow {
  return row.score !== null && row.grade !== null && row.rank !== null;
}

/** Response envelope of GET /api/v1/ranking. */
export interface RankingResponse {
  run_id: string;
  computed_at: string;
  /** All returned rows (scored + unscored) after the universe filter. */
  total: number;
  /** Number of scored rows; derived from `total` when the API omits it. */
  scored_total?: number;
  scoredTotal?: number;
  page: number;
  page_size: number;
  rows: RankingRow[];
}

/** All six pillar keys (design §6). */
export const PILLAR_KEYS = [
  "ml",
  "value",
  "quality",
  "graham",
  "sentiment",
  "analysts",
] as const;

export type PillarKey = (typeof PILLAR_KEYS)[number];

/** Display names for the pillar keys. */
export const PILLAR_LABELS: Record<PillarKey, string> = {
  ml: "ML",
  value: "Value",
  quality: "Quality",
  graham: "Graham",
  sentiment: "Sentiment",
  analysts: "Analysts",
};
