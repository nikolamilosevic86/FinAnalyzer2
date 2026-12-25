/**
 * ML API tests: malformed payloads are rejected, and the mutating calls
 * use the right method, URL and body (never retried: POST/PUT).
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  fetchMlStatus,
  initializeMl,
  resolveGate,
  stopMlRun,
  updateMlSettings,
  type MlModel,
  type MlStatus,
} from "./ml";

const RUN = {
  state: "idle",
  run_id: null,
  started_at: null,
  finished_at: null,
  current_stage: null,
  message: "",
  progress: 0,
  published_runs: 0,
  last_error: null,
  stages: [],
};

const STATUS: MlStatus = {
  settings: { enabled: true, override_gate: false },
  effective: false,
  effective_reason: "No model has been trained yet.",
  model: null,
  run: RUN as MlStatus["run"],
};

/** A model report as stored before the v2 rebuild (no gate/spread fields). */
const LEGACY_MODEL = {
  trained_at: "2026-12-24T10:00:00Z",
  model_name: "random_forest",
  model_version: "v1",
  status: "ok",
  passed_gate: true,
  gate_auc: 0.65,
  mean_auc: 0.7,
  rows_train: 100,
  tickers_scored: 10,
  positive_rate: 0.4,
  reason: null,
  folds: [
    {
      train_year: 2018,
      test_year: 2019,
      auc: 0.7,
      accuracy: 0.6,
      precision: 0.6,
      recall: 0.5,
      n_train: 50,
      n_test: 50,
    },
  ],
  feature_importance: [],
};

const V2_MODEL: MlModel = {
  ...(LEGACY_MODEL as MlModel),
  model_version: "v2",
  gate_auc: 0.53,
  gate: { min_mean_auc: 0.53, min_win_share: 0.7, min_mean_spread: 0 },
  mean_auc: 0.555,
  win_share: 0.8,
  mean_spread: 0.042,
  label_definition: "1-year total return ≥ 10%",
  training_population:
    "S&P 500 members at each month-end (point-in-time), monthly snapshots since 2010",
  feature_set_version: "features-v2",
  feature_count: 42,
  folds: [
    {
      train_year: 2018,
      test_year: 2019,
      auc: 0.56,
      accuracy: 0.6,
      precision: 0.6,
      recall: 0.5,
      n_train: 50,
      n_test: 50,
      top_bottom_spread: -0.013,
      months: 12,
    },
  ],
};

function stub(body: unknown, status = 200): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn(() =>
    Promise.resolve(new Response(JSON.stringify(body), { status })),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("ml api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("returns a well-formed status unchanged", async () => {
    stub(STATUS);
    await expect(fetchMlStatus()).resolves.toEqual(STATUS);
  });

  it("rejects a payload without settings", async () => {
    stub({ ...STATUS, settings: null });
    await expect(fetchMlStatus()).rejects.toThrow();
  });

  it("rejects a payload whose run is not a pipeline status", async () => {
    stub({ ...STATUS, run: { state: "bogus", stages: [] } });
    await expect(fetchMlStatus()).rejects.toThrow();
  });

  it("rejects a payload with a malformed model", async () => {
    stub({ ...STATUS, model: { status: "ok" } });
    await expect(fetchMlStatus()).rejects.toThrow();
  });

  it("accepts a v2 model report with gate criteria and spreads", async () => {
    const body = { ...STATUS, model: V2_MODEL };
    stub(body);
    await expect(fetchMlStatus()).resolves.toEqual(body);
  });

  it("accepts a legacy model report without the v2 fields", async () => {
    const body = { ...STATUS, model: LEGACY_MODEL };
    stub(body);
    await expect(fetchMlStatus()).resolves.toEqual(body);
  });

  it("accepts the API's explicit nulls for fields an old or skipped run did not record", async () => {
    const model = {
      ...LEGACY_MODEL,
      gate: null,
      win_share: null,
      mean_spread: null,
      label_definition: null,
      training_population: null,
      feature_set_version: null,
      feature_count: null,
      folds: [{ ...LEGACY_MODEL.folds[0], top_bottom_spread: null, months: 0 }],
    };
    const body = { ...STATUS, model };
    stub(body);
    await expect(fetchMlStatus()).resolves.toEqual(body);
  });

  it("rejects a model whose gate lacks a numeric minimum AUC", async () => {
    stub({ ...STATUS, model: { ...V2_MODEL, gate: { min_mean_auc: "high" } } });
    await expect(fetchMlStatus()).rejects.toThrow();
  });

  it("rejects a model whose win share is not a number", async () => {
    stub({ ...STATUS, model: { ...V2_MODEL, win_share: "80%" } });
    await expect(fetchMlStatus()).rejects.toThrow();
  });

  it("rejects a fold whose spread is not a number", async () => {
    const fold = { ...V2_MODEL.folds[0], top_bottom_spread: "1%" };
    stub({ ...STATUS, model: { ...V2_MODEL, folds: [fold] } });
    await expect(fetchMlStatus()).rejects.toThrow();
  });

  it("POSTs initialize and returns the run status", async () => {
    const fetchMock = stub({ ...RUN, state: "running" }, 202);
    await expect(initializeMl()).resolves.toMatchObject({ state: "running" });
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/ml/initialize", {
      method: "POST",
    });
  });

  it("POSTs stop", async () => {
    const fetchMock = stub({ ...RUN, state: "stopping" });
    await expect(stopMlRun()).resolves.toMatchObject({ state: "stopping" });
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/ml/stop", {
      method: "POST",
    });
  });

  it("PUTs the settings as JSON and returns the new status", async () => {
    const fetchMock = stub(STATUS);
    const settings = { enabled: false, override_gate: true };
    await expect(updateMlSettings(settings)).resolves.toEqual(STATUS);
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/ml/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(settings),
    });
  });

  it("resolves the gate criteria reported by a v2 model", () => {
    expect(resolveGate(V2_MODEL)).toEqual({
      min_mean_auc: 0.53,
      min_win_share: 0.7,
      min_mean_spread: 0,
    });
  });

  it("falls back to gate_auc and unknown criteria for a legacy model", () => {
    expect(resolveGate(LEGACY_MODEL as MlModel)).toEqual({
      min_mean_auc: 0.65,
      min_win_share: null,
      min_mean_spread: null,
    });
  });

  it("surfaces a 409 problem as an ApiError", async () => {
    stub(
      {
        type: "https://finanalyzer2.dev/errors/conflict",
        title: "Conflict",
        detail: "A run is already active.",
        status: 409,
      },
      409,
    );
    await expect(initializeMl()).rejects.toMatchObject({
      status: 409,
      detail: "A run is already active.",
    });
  });
});
