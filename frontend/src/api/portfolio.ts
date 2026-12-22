/**
 * Typed API response shapes for the portfolio endpoints (P6.4/P6.5).
 *
 * Mirrors the backend's Pydantic response models (app/api/portfolio.py) —
 * kept in sync manually until the OpenAPI codegen lands.
 */

/** One holding with its sector and fractional risk contribution. */
export interface PortfolioHolding {
  ticker: string;
  weight: number;
  sector: string | null;
  risk_contribution: number;
}

/** The correlation matrix of the selected names (heatmap input). */
export interface CorrelationMatrix {
  tickers: string[];
  matrix: number[][];
}

/** One point on the efficient frontier. */
export interface FrontierPoint {
  kind: "min_vol" | "max_sharpe" | "user";
  exp_return: number;
  exp_vol: number;
  sharpe: number;
  weights: Record<string, number>;
}

/** Wizard parameters (POST /portfolio/optimize body). */
export interface OptimizeRequest {
  n_assets: number;
  universe: "all" | "sp500" | "europe";
  max_weight: number;
  sector_cap: number;
  min_weight: number;
  gamma: number;
  min_adv_usd: number;
  include_frontier: boolean;
}

/** Response envelope of POST /portfolio/optimize. */
export interface OptimizeResponse {
  portfolio_id: string;
  status: string;
  weights: Record<string, number>;
  metrics: Record<string, number>;
  frontier: FrontierPoint[] | null;
  explanation: string;
  binding_constraints: string[] | null;
  dropped: string[];
  fx_rates_used: Record<string, number>;
  holdings: PortfolioHolding[];
  correlation: CorrelationMatrix | null;
}

/** One saved portfolio in the landing list. */
export interface PortfolioSummary {
  portfolio_id: string;
  created_at: string;
  universe: string;
  n_holdings: number;
  status: string;
}

/** Response envelope of GET /portfolio. */
export interface PortfolioListResponse {
  portfolios: PortfolioSummary[];
}

/** Response envelope of GET /portfolio/{id}. */
export interface PortfolioDetailResponse {
  portfolio_id: string;
  created_at: string;
  params: Record<string, unknown>;
  weights: Record<string, number>;
  metrics: Record<string, number>;
  explanation: string | null;
  binding_constraints: string[] | null;
}

/** Response envelope of GET /portfolio/{id}/frontier. */
export interface FrontierResponse {
  portfolio_id: string;
  points: FrontierPoint[] | null;
}
