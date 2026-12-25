/**
 * ML API tests: malformed payloads are rejected, and the mutating calls
 * use the right method, URL and body (never retried: POST/PUT).
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  fetchMlStatus,
  initializeMl,
  stopMlRun,
  updateMlSettings,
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
