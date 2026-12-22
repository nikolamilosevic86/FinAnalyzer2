/**
 * API client with retry semantics (P2.10, design §4.8).
 *
 * Idempotent GETs auto-retry transient failures (502/503/504) with
 * exponential backoff; mutations (POST/PUT/DELETE) never retry — a
 * retried mutation could double-apply a user action.
 */
import { ApiError, parseProblemJson } from "./errors";

export interface FetchWithRetryOptions extends RequestInit {
  /** Injectable fetch for tests. */
  fetchImpl?: typeof fetch;
  /** Maximum retries after the initial attempt (default 2). */
  maxRetries?: number;
  /** Base backoff delay in ms (default 500; doubles each attempt). */
  baseDelayMs?: number;
}

const RETRYABLE_STATUSES = new Set([502, 503, 504]);
const IDEMPOTENT_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * Fetch with design §4.8 retry semantics.
 *
 * @throws {ApiError} The parsed problem+json of the last failed response.
 */
export async function fetchWithRetry(
  url: string,
  options: FetchWithRetryOptions = {},
): Promise<Response> {
  const {
    fetchImpl = fetch,
    maxRetries = 2,
    baseDelayMs = 500,
    method = "GET",
    ...rest
  } = options;

  const canRetry = IDEMPOTENT_METHODS.has(method.toUpperCase());
  const attempts = canRetry ? maxRetries + 1 : 1;

  let lastError: ApiError | null = null;
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    if (attempt > 0) {
      await delay(baseDelayMs * 2 ** (attempt - 1));
    }
    const response = await fetchImpl(url, { method, ...rest });
    if (response.ok) {
      return response;
    }
    const body = await response.json().catch(() => ({}));
    lastError = parseProblemJson(body, response.status);
    // Retry only transient server errors on idempotent methods.
    if (!canRetry || !RETRYABLE_STATUSES.has(response.status)) {
      throw lastError;
    }
  }
  throw lastError ?? new ApiError({}, 500);
}
