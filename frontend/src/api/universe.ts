/**
 * Typed API shapes and fetch functions for the analysis scope
 * (`/api/v1/universe/scope`): the common core universe or every company.
 */
import { fetchWithRetry } from "./client";

/** `core` = S&P 500 + Nasdaq-100 + Euro Stoxx 50 + DAX; `full` = every company. */
export type UniverseScope = "core" | "full";

/** Response of `GET`/`PUT /api/v1/universe/scope`. */
export interface UniverseScopeStatus {
  scope: UniverseScope;
  core_count: number;
  full_count: number;
}

const URL = "/api/v1/universe/scope";

function isStatus(value: unknown): value is UniverseScopeStatus {
  if (typeof value !== "object" || value === null) return false;
  const body = value as Record<string, unknown>;
  return (
    (body.scope === "core" || body.scope === "full") &&
    typeof body.core_count === "number" &&
    typeof body.full_count === "number"
  );
}

async function parse(response: Response): Promise<UniverseScopeStatus> {
  const body: unknown = await response.json();
  if (!isStatus(body)) throw new TypeError("Unexpected universe scope payload");
  return body;
}

/**
 * Fetch the current analysis scope and the size of each choice.
 *
 * @throws {TypeError} If the payload is not a valid status.
 */
export async function fetchUniverseScope(): Promise<UniverseScopeStatus> {
  return parse(await fetchWithRetry(URL));
}

/**
 * Choose the analysis scope.
 *
 * @throws {ApiError} On 409 (a refresh or ML run is active).
 */
export async function updateUniverseScope(
  scope: UniverseScope,
): Promise<UniverseScopeStatus> {
  return parse(
    await fetchWithRetry(URL, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ scope }),
    }),
  );
}
