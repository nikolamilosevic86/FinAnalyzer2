/**
 * Pure helpers for the portfolio wizard (P6.5, design §4.4).
 *
 * Parameter ranges mirror the backend's validated ranges exactly
 * (app/portfolio/service.py) so the wizard blocks invalid input before
 * it reaches the API. Kept framework-free for direct vitest coverage.
 */

/** Validated parameter ranges (design §4.4). */
export const WIZARD_RANGES = {
  nAssets: { min: 5, max: 50, default: 10 },
  maxWeight: { min: 0.05, max: 0.25, default: 0.25 },
  sectorCap: { min: 0.01, max: 0.5, default: 0.5 },
  minWeight: { min: 0, max: 0.1, default: 0.02 },
  gamma: { min: 0.01, max: 20, default: 2.5 },
  minAdvUsd: { min: 0, max: 100_000_000, default: 250_000 },
} as const;

export type Universe = "all" | "sp500" | "europe";

export const UNIVERSES: { value: Universe; label: string }[] = [
  { value: "all", label: "All tracked (US + Europe)" },
  { value: "sp500", label: "S&P 500 screen" },
  { value: "europe", label: "Euro Stoxx 50 + DAX" },
];

/** The wizard's parameter set. */
export interface WizardParams {
  nAssets: number;
  universe: Universe;
  maxWeight: number;
  sectorCap: number;
  minWeight: number;
  gamma: number;
  minAdvUsd: number;
}

/** The default parameter set. */
export function defaultParams(): WizardParams {
  return {
    nAssets: WIZARD_RANGES.nAssets.default,
    universe: "all",
    maxWeight: WIZARD_RANGES.maxWeight.default,
    sectorCap: WIZARD_RANGES.sectorCap.default,
    minWeight: WIZARD_RANGES.minWeight.default,
    gamma: WIZARD_RANGES.gamma.default,
    minAdvUsd: WIZARD_RANGES.minAdvUsd.default,
  };
}

/**
 * Validate the wizard parameters; return per-field error messages
 * (empty object = valid). Mirrors the backend's 422 messages.
 */
export function validateParams(params: WizardParams): Record<string, string> {
  const errors: Record<string, string> = {};
  const r = WIZARD_RANGES;
  if (
    !Number.isFinite(params.nAssets) ||
    params.nAssets < r.nAssets.min ||
    params.nAssets > r.nAssets.max
  ) {
    errors.nAssets = `Number of names must be between ${r.nAssets.min} and ${r.nAssets.max}`;
  }
  if (
    !Number.isFinite(params.maxWeight) ||
    params.maxWeight < r.maxWeight.min ||
    params.maxWeight > r.maxWeight.max
  ) {
    errors.maxWeight = `Per-name cap must be between ${r.maxWeight.min * 100}% and ${r.maxWeight.max * 100}%`;
  }
  if (
    !Number.isFinite(params.sectorCap) ||
    params.sectorCap <= 0 ||
    params.sectorCap > r.sectorCap.max
  ) {
    errors.sectorCap = `Sector cap must be between 0 and ${r.sectorCap.max * 100}%`;
  }
  if (
    !Number.isFinite(params.minWeight) ||
    params.minWeight < r.minWeight.min ||
    params.minWeight > r.minWeight.max
  ) {
    errors.minWeight = `Minimum weight must be between ${r.minWeight.min * 100}% and ${r.minWeight.max * 100}%`;
  }
  if (
    !Number.isFinite(params.gamma) ||
    params.gamma <= 0 ||
    params.gamma > r.gamma.max
  ) {
    errors.gamma = `Risk aversion must be between 0 and ${r.gamma.max}`;
  }
  if (
    !Number.isFinite(params.minAdvUsd) ||
    params.minAdvUsd < 0 ||
    params.minAdvUsd > r.minAdvUsd.max
  ) {
    errors.minAdvUsd = "Liquidity floor must be zero or a positive USD amount";
  }
  // Cross-field: a fully-invested portfolio must be reachable.
  if (!errors.maxWeight && params.maxWeight * params.nAssets < 1) {
    errors.maxWeight = `A ${params.nAssets}-name portfolio needs a per-name cap of at least ${(100 / params.nAssets).toFixed(1)}% to reach 100% invested`;
  }
  // Cross-field: the floor cannot exceed the cap (mirrors the backend's
  // typed InfeasibleConstraintsError).
  if (
    !errors.minWeight &&
    !errors.maxWeight &&
    params.minWeight > params.maxWeight
  ) {
    errors.minWeight = "Minimum weight cannot exceed the per-name cap";
  }
  return errors;
}

/** Build the API request body from validated wizard parameters. */
export function toRequest(params: WizardParams): OptimizeRequestShape {
  return {
    n_assets: params.nAssets,
    universe: params.universe,
    max_weight: params.maxWeight,
    sector_cap: params.sectorCap,
    min_weight: params.minWeight,
    gamma: params.gamma,
    min_adv_usd: params.minAdvUsd,
    include_frontier: true,
  };
}

/** Minimal structural shape (avoids importing the API module here). */
export interface OptimizeRequestShape {
  n_assets: number;
  universe: Universe;
  max_weight: number;
  sector_cap: number;
  min_weight: number;
  gamma: number;
  min_adv_usd: number;
  include_frontier: boolean;
}

/** Format a weight (0–1) as a percentage string with 1 decimal. */
export function formatWeight(weight: number): string {
  return `${(weight * 100).toFixed(1)}%`;
}

/** The display label for a frontier point kind. */
export function kindLabel(kind: string): string {
  if (kind === "min_vol") return "Min vol";
  if (kind === "max_sharpe") return "Max Sharpe";
  return "Your portfolio";
}

/** Build a CSV export of the allocation (ticker, weight, sector, risk %). */
export function allocationCsv(
  rows: {
    ticker: string;
    weight: number;
    sector: string | null;
    risk_contribution: number;
  }[],
): string {
  const header = "ticker,weight,sector,risk_contribution";
  const lines = rows.map(
    (row) =>
      `${row.ticker},${row.weight.toFixed(6)},${row.sector ?? ""},${row.risk_contribution.toFixed(6)}`,
  );
  return [header, ...lines].join("\n");
}
