/**
 * Typed API shapes and fetch functions for the ML model
 * (`/api/v1/ml`): status, initialise/stop run, and the use-the-model
 * settings.
 */
import { fetchWithRetry } from "./client";
import { isPipelineStatus, type PipelineStatus } from "./pipeline";

/** Outcome of the last training run. */
export type MlModelStatus = "ok" | "below_gate" | "skipped";

/** Walk-forward result for one test year. */
export interface MlFold {
  train_year: number;
  test_year: number;
  /** Area under the ROC curve (0.5 = coin flip); null for a single-class test year. */
  auc: number | null;
  accuracy: number | null;
  precision: number | null;
  recall: number | null;
  n_train: number;
  n_test: number;
}

/** One feature's share of the model's decisions. */
export interface MlFeatureImportance {
  feature: string;
  /** Relative importance in [0, 1]. */
  importance: number;
}

/** The most recently trained model and how well it predicted past years. */
export interface MlModel {
  trained_at: string;
  model_name: string;
  model_version: string;
  status: MlModelStatus;
  passed_gate: boolean;
  /** Minimum mean AUC required to use the model (0.65). */
  gate_auc: number;
  mean_auc: number | null;
  rows_train: number;
  tickers_scored: number;
  /** Share of training rows labelled as having beaten the market, in [0, 1]. */
  positive_rate: number | null;
  /** Why the model was skipped or fell below the gate. */
  reason: string | null;
  folds: MlFold[];
  feature_importance: MlFeatureImportance[];
}

/** User choice about using the model in the ranking. */
export interface MlSettings {
  enabled: boolean;
  override_gate: boolean;
}

/** Response of `GET /api/v1/ml` and `PUT /api/v1/ml/settings`. */
export interface MlStatus {
  settings: MlSettings;
  /** Whether the ML pillar is used in the ranking right now. */
  effective: boolean;
  /** Human-readable explanation of `effective`. */
  effective_reason: string;
  model: MlModel | null;
  /** The initialise run (state idle when none). */
  run: PipelineStatus;
}

const BASE_URL = "/api/v1/ml";

const MODEL_STATUSES: readonly MlModelStatus[] = [
  "ok",
  "below_gate",
  "skipped",
];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isModel(value: unknown): value is MlModel {
  return (
    isRecord(value) &&
    MODEL_STATUSES.includes(value.status as MlModelStatus) &&
    typeof value.gate_auc === "number" &&
    Array.isArray(value.folds) &&
    Array.isArray(value.feature_importance)
  );
}

function isSettings(value: unknown): value is MlSettings {
  return (
    isRecord(value) &&
    typeof value.enabled === "boolean" &&
    typeof value.override_gate === "boolean"
  );
}

/** Reject anything that is not an MlStatus so the UI never renders bad data. */
async function parseMlStatus(response: Response): Promise<MlStatus> {
  const body: unknown = await response.json();
  if (
    !isRecord(body) ||
    !isSettings(body.settings) ||
    typeof body.effective !== "boolean" ||
    !isPipelineStatus(body.run) ||
    (body.model !== null && !isModel(body.model))
  ) {
    throw new TypeError("Unexpected ML status payload");
  }
  return body as unknown as MlStatus;
}

async function parseRun(response: Response): Promise<PipelineStatus> {
  const body: unknown = await response.json();
  if (!isPipelineStatus(body)) {
    throw new TypeError("Unexpected ML run payload");
  }
  return body;
}

/**
 * Fetch the ML model status.
 *
 * @throws {TypeError} If the payload is not a valid status.
 */
export async function fetchMlStatus(): Promise<MlStatus> {
  return parseMlStatus(await fetchWithRetry(BASE_URL));
}

/**
 * Start the initialise (download + train + evaluate) run.
 *
 * @throws {ApiError} On 409 (a run is already active).
 */
export async function initializeMl(): Promise<PipelineStatus> {
  return parseRun(
    await fetchWithRetry(`${BASE_URL}/initialize`, { method: "POST" }),
  );
}

/**
 * Stop the active initialise run.
 *
 * @throws {ApiError} On 409 (no run is active).
 */
export async function stopMlRun(): Promise<PipelineStatus> {
  return parseRun(await fetchWithRetry(`${BASE_URL}/stop`, { method: "POST" }));
}

/** Save the use-the-model settings and return the refreshed status. */
export async function updateMlSettings(
  settings: MlSettings,
): Promise<MlStatus> {
  return parseMlStatus(
    await fetchWithRetry(`${BASE_URL}/settings`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(settings),
    }),
  );
}
