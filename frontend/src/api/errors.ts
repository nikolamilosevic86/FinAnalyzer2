/**
 * Typed API error handling (P2.10, design §4.8).
 *
 * Every non-2xx backend response is RFC 7807 problem+json (P2.11);
 * `parseProblemJson` converts it into an `ApiError` carrying the
 * correlation ID the user can quote to support.
 */

/** The RFC 7807 envelope the backend emits (design §4.8). */
export interface ProblemJson {
  type?: string;
  title?: string;
  detail?: string;
  status?: number;
  correlation_id?: string;
}

/** Typed error for every non-2xx API response. */
export class ApiError extends Error {
  readonly type: string;
  readonly title: string;
  readonly detail: string;
  readonly status: number;
  readonly correlationId: string;

  constructor(problem: ProblemJson, status: number) {
    super(
      problem.detail ?? problem.title ?? `Request failed with status ${status}`,
    );
    this.name = "ApiError";
    this.type = problem.type ?? "https://finanalyzer2.dev/errors/unknown";
    this.title = problem.title ?? "Something went wrong";
    this.detail =
      problem.detail ?? problem.title ?? "An unexpected error occurred.";
    this.status = problem.status ?? status;
    this.correlationId = problem.correlation_id ?? "";
  }

  /** Only transient server-side failures are worth retrying. */
  get isRetryable(): boolean {
    return this.status === 502 || this.status === 503 || this.status === 504;
  }
}

/**
 * Convert a response body into an ApiError; non-problem bodies fall back
 * to a generic envelope (never a raw exception text in the UI).
 */
export function parseProblemJson(body: unknown, status: number): ApiError {
  const problem =
    typeof body === "object" && body !== null && "type" in body
      ? (body as ProblemJson)
      : {};
  return new ApiError(problem, status);
}
