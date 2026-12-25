/**
 * Pipeline API tests: payloads that are not a valid PipelineStatus are
 * rejected so the UI never renders from malformed data.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchPipelineStatus } from "./pipeline";

function stub(body: unknown): void {
  vi.stubGlobal(
    "fetch",
    vi.fn(() =>
      Promise.resolve(new Response(JSON.stringify(body), { status: 200 })),
    ),
  );
}

describe("fetchPipelineStatus", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("rejects a payload without a known state", async () => {
    stub({ run_id: "", rows: [] });
    await expect(fetchPipelineStatus()).rejects.toThrow();
  });

  it("rejects a payload whose stages are not a list", async () => {
    stub({ state: "running", stages: null });
    await expect(fetchPipelineStatus()).rejects.toThrow();
  });

  it("returns a well-formed status unchanged", async () => {
    const status = { state: "idle", stages: [], progress: 0 };
    stub(status);
    await expect(fetchPipelineStatus()).resolves.toMatchObject(status);
  });
});
