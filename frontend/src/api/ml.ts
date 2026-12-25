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
  /**
   * Mean 1-year return of the model's top-10% picks minus its bottom-10%
   * picks in that year (decimal fraction, can be negative). Absent or null
   * in reports stored before the v2 model.
   */
  top_bottom_spread?: number | null;
  /** Number of monthly snapshots tested in that year (absent before v2). */
  months?: number;
}

/** The three quality-gate criteria the model must all meet to be used. */
export interface MlGate {
  /** Minimum mean within-month AUC (e.g. 0.53). */
  min_mean_auc: number;
  /** Minimum share of test years with AUC above 0.5 (decimal fraction). */
  min_win_share: number;
  /** Minimum mean top-vs-bottom 10% return spread (decimal fraction). */
  min_mean_spread: number;
}

/**
 * Gate criteria with unknown thresholds as null — what the UI shows for a
 * report stored before the v2 model, which only recorded `gate_auc`.
 */
export interface MlGateCriteria {
  min_mean_auc: number;
  min_win_share: number | null;
  min_mean_spread: number | null;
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
  /** Minimum mean AUC required to use the model; equals `gate.min_mean_auc`. */
  gate_auc: number;
  /** All quality-gate criteria (null or absent in reports stored before v2). */
  gate?: MlGate | null;
  /** Mean within-month AUC over the test years (0.5 = coin flip). */
  mean_auc: number | null;
  /** Share of test years with AUC above 0.5 (decimal fraction, 0..1). */
  win_share?: number | null;
  /** Mean top-vs-bottom 10% 1-year return spread (decimal fraction). */
  mean_spread?: number | null;
  /** What the model predicts, e.g. "1-year total return ≥ 10%". */
  label_definition?: string | null;
  /** Which stocks and dates the model was trained on. */
  training_population?: string | null;
  feature_set_version?: string | null;
  feature_count?: number | null;
  rows_train: number;
  tickers_scored: number;
  /** Share of training rows with a 1-year return ≥ 10%, in [0, 1]. */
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

/** Optional v2 fields may be absent (older reports), null or a number. */
function isOptionalNumber(value: unknown): boolean {
  return value === undefined || value === null || typeof value === "number";
}

/** The API sends `null` for fields an older or skipped run did not record. */
function isOptionalString(value: unknown): boolean {
  return value === undefined || value === null || typeof value === "string";
}

function isGate(value: unknown): boolean {
  return (
    value === undefined ||
    value === null ||
    (isRecord(value) &&
      typeof value.min_mean_auc === "number" &&
      isOptionalNumber(value.min_win_share) &&
      isOptionalNumber(value.min_mean_spread))
  );
}

function isFold(value: unknown): boolean {
  return (
    isRecord(value) &&
    isOptionalNumber(value.top_bottom_spread) &&
    (value.months === undefined || typeof value.months === "number")
  );
}

function isModel(value: unknown): value is MlModel {
  return (
    isRecord(value) &&
    MODEL_STATUSES.includes(value.status as MlModelStatus) &&
    typeof value.gate_auc === "number" &&
    isGate(value.gate) &&
    isOptionalNumber(value.win_share) &&
    isOptionalNumber(value.mean_spread) &&
    isOptionalString(value.label_definition) &&
    isOptionalString(value.training_population) &&
    isOptionalString(value.feature_set_version) &&
    isOptionalNumber(value.feature_count) &&
    Array.isArray(value.folds) &&
    value.folds.every(isFold) &&
    Array.isArray(value.feature_importance)
  );
}

/**
 * The model's quality-gate criteria, falling back for reports stored
 * before the v2 model: the AUC minimum comes from `gate_auc` and the other
 * thresholds are unknown (null, shown as N/A).
 *
 * @param model The trained model report.
 * @returns The three gate thresholds (decimal fractions; AUC in 0..1).
 */
export function resolveGate(model: MlModel): MlGateCriteria {
  return {
    min_mean_auc: model.gate?.min_mean_auc ?? model.gate_auc,
    min_win_share: model.gate?.min_win_share ?? null,
    min_mean_spread: model.gate?.min_mean_spread ?? null,
  };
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
