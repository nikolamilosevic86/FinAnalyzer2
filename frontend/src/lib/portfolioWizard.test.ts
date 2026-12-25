/**
 * Tests for the portfolio wizard pure helpers (P6.5, design §4.4).
 *
 * Covers: parameter range validation (mirrors the backend's 422s),
 * the cross-field feasibility rule, request-body mapping, weight
 * formatting, and the CSV export.
 */
import { describe, expect, it } from "vitest";
import {
  allocationCsv,
  defaultParams,
  formatWeight,
  toRequest,
  validateParams,
  WIZARD_RANGES,
} from "./portfolioWizard";

describe("validateParams", () => {
  it("accepts the default parameter set", () => {
    expect(validateParams(defaultParams())).toEqual({});
  });

  it("rejects n_assets below 5 and above 50", () => {
    expect(
      validateParams({ ...defaultParams(), nAssets: 4 }).nAssets,
    ).toBeDefined();
    expect(
      validateParams({ ...defaultParams(), nAssets: 51 }).nAssets,
    ).toBeDefined();
  });

  it("rejects max_weight outside 5–25%", () => {
    expect(
      validateParams({ ...defaultParams(), maxWeight: 0.04 }).maxWeight,
    ).toBeDefined();
    expect(
      validateParams({ ...defaultParams(), maxWeight: 0.26 }).maxWeight,
    ).toBeDefined();
  });

  it("rejects sector_cap above 50% or non-positive", () => {
    expect(
      validateParams({ ...defaultParams(), sectorCap: 0.51 }).sectorCap,
    ).toBeDefined();
    expect(
      validateParams({ ...defaultParams(), sectorCap: 0 }).sectorCap,
    ).toBeDefined();
  });

  it("rejects a cap that cannot reach full investment", () => {
    // 5 names × 10% cap = 50% < 100% — infeasible.
    const errors = validateParams({
      ...defaultParams(),
      nAssets: 5,
      maxWeight: 0.1,
    });
    expect(errors.maxWeight).toContain("at least");
  });

  it("rejects non-positive gamma and negative liquidity floor", () => {
    expect(
      validateParams({ ...defaultParams(), gamma: 0 }).gamma,
    ).toBeDefined();
    expect(
      validateParams({ ...defaultParams(), minAdvUsd: -1 }).minAdvUsd,
    ).toBeDefined();
  });
});

describe("toRequest", () => {
  it("maps wizard params to the API body with the frontier enabled", () => {
    const request = toRequest(defaultParams());
    expect(request).toEqual({
      n_assets: WIZARD_RANGES.nAssets.default,
      universe: "all",
      max_weight: WIZARD_RANGES.maxWeight.default,
      sector_cap: WIZARD_RANGES.sectorCap.default,
      min_weight: WIZARD_RANGES.minWeight.default,
      gamma: WIZARD_RANGES.gamma.default,
      min_adv_usd: WIZARD_RANGES.minAdvUsd.default,
      include_frontier: true,
    });
  });
});

describe("formatWeight", () => {
  it("formats a 0–1 weight as a 1-decimal percentage", () => {
    expect(formatWeight(0.2531)).toBe("25.3%");
    expect(formatWeight(0.02)).toBe("2.0%");
  });
});

describe("allocationCsv", () => {
  it("emits a header and one row per holding", () => {
    const csv = allocationCsv([
      {
        ticker: "AAPL",
        weight: 0.25,
        sector: "Technology",
        risk_contribution: 0.3,
      },
      { ticker: "ASML", weight: 0.75, sector: null, risk_contribution: 0.7 },
    ]);
    const lines = csv.split("\n");
    expect(lines[0]).toBe("ticker,weight,sector,risk_contribution");
    expect(lines[1]).toBe("AAPL,0.250000,Technology,0.300000");
    expect(lines[2]).toBe("ASML,0.750000,,0.700000");
  });
});
