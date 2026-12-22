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
  score: number;
  grade: string;
  rank: number;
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
}

/** Response envelope of GET /api/v1/ranking. */
export interface RankingResponse {
  run_id: string;
  computed_at: string;
  total: number;
  page: number;
  page_size: number;
  rows: RankingRow[];
}

/** All six pillar keys (design §6). */
export const PILLAR_KEYS = ["ml", "value", "quality", "graham", "sentiment", "analysts"] as const;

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
