/**
 * Typed API shapes and fetch functions for the data-refresh pipeline.
 *
 * Mirrors the backend `PipelineStatus` model (`/api/v1/pipeline`).
 */
import { fetchWithRetry } from "./client";

/** Lifecycle state of the refresh pipeline. */
export type PipelineState =
  | "idle"
  | "running"
  | "pausing"
  | "paused"
  | "stopping"
  | "completed"
  | "stopped"
  | "failed";

/** Progress status of one pipeline stage. */
export type StageStatus = "pending" | "running" | "done" | "skipped" | "failed";

/** One stage of the pipeline (universe, prices, …, scoring). */
export interface PipelineStage {
  name: string;
  label: string;
  status: StageStatus;
  /** Items processed so far. */
  done: number;
  /** Items to process in total (0 when unknown). */
  total: number;
  /** Items that failed (a subset of the processed ones). */
  failed: number;
}

/** Response of every `/api/v1/pipeline` endpoint. */
export interface PipelineStatus {
  state: PipelineState;
  run_id: string | null;
  started_at: string | null;
  finished_at: string | null;
  current_stage: string | null;
  message: string;
  /** Overall progress as a fraction in [0, 1]. */
  progress: number;
  /** Increments each time a new scoring run is published. */
  published_runs: number;
  last_error: string | null;
  stages: PipelineStage[];
}

/** User actions that mutate the pipeline. */
export type PipelineAction = "start" | "pause" | "resume" | "stop";

const BASE_URL = "/api/v1/pipeline";

/** States in which a run is in flight (the status is worth polling). */
export const ACTIVE_STATES: readonly PipelineState[] = [
  "running",
  "pausing",
  "paused",
  "stopping",
];

/** States in which a run has ended. */
export const TERMINAL_STATES: readonly PipelineState[] = [
  "completed",
  "stopped",
  "failed",
];

/** Whether a run is currently in flight. */
export function isActiveState(state: PipelineState | undefined): boolean {
  return state !== undefined && ACTIVE_STATES.includes(state);
}

/** Whether a run has ended (completed, stopped or failed). */
export function isTerminalState(state: PipelineState | undefined): boolean {
  return state !== undefined && TERMINAL_STATES.includes(state);
}

const ALL_STATES: readonly PipelineState[] = [
  ...ACTIVE_STATES,
  ...TERMINAL_STATES,
  "idle",
];

/** Whether a value has the shape of a PipelineStatus. */
export function isPipelineStatus(value: unknown): value is PipelineStatus {
  const candidate = value as Partial<PipelineStatus> | null;
  return (
    typeof candidate === "object" &&
    candidate !== null &&
    ALL_STATES.includes(candidate.state as PipelineState) &&
    Array.isArray(candidate.stages)
  );
}

/** Parse a response body, rejecting anything that is not a PipelineStatus. */
async function parseStatus(response: Response): Promise<PipelineStatus> {
  const body: unknown = await response.json();
  if (!isPipelineStatus(body)) {
    throw new TypeError("Unexpected pipeline status payload");
  }
  return body;
}

/**
 * Fetch the current pipeline status.
 *
 * @throws {TypeError} If the payload is not a valid status.
 */
export async function fetchPipelineStatus(): Promise<PipelineStatus> {
  return parseStatus(await fetchWithRetry(BASE_URL));
}

/**
 * Send a pipeline control action (never retried: POST).
 *
 * @throws {ApiError} On 409 (action invalid for the current state) or
 *   any other non-2xx response.
 */
export async function postPipelineAction(
  action: PipelineAction,
): Promise<PipelineStatus> {
  const response = await fetchWithRetry(`${BASE_URL}/${action}`, {
    method: "POST",
  });
  return parseStatus(response);
}
