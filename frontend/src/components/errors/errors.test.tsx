/**
 * Error infrastructure tests (P2.10, design §4.8).
 *
 * Typed API error class parses the RFC 7807 envelope; PanelErrorCard
 * renders message + Retry + correlation ID; route-level ErrorBoundary
 * keeps the navbar; idempotent GETs auto-retry with backoff, mutations
 * never do.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError, parseProblemJson } from "../../api/errors";
import { PanelErrorCard } from "../../components/errors/PanelErrorCard";
import { RouteErrorBoundary } from "../../components/errors/RouteErrorBoundary";
import { fetchWithRetry } from "../../api/client";

const PROBLEM = {
  type: "https://finanalyzer2.dev/errors/provider-unavailable",
  title: "Data source temporarily unavailable",
  detail: "Price data for NVDA is temporarily unavailable.",
  status: 503,
  correlation_id: "01JGQ9ABCDEF",
};

describe("ApiError / parseProblemJson", () => {
  it("parses the RFC 7807 envelope fields", () => {
    const error = parseProblemJson(PROBLEM, 503);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.type).toBe(
      "https://finanalyzer2.dev/errors/provider-unavailable",
    );
    expect(error.title).toBe("Data source temporarily unavailable");
    expect(error.detail).toBe(
      "Price data for NVDA is temporarily unavailable.",
    );
    expect(error.status).toBe(503);
    expect(error.correlationId).toBe("01JGQ9ABCDEF");
  });

  it("falls back to a generic envelope for non-problem responses", () => {
    const error = parseProblemJson({ not: "a problem" }, 500);
    expect(error.status).toBe(500);
    expect(error.title).toBe("Something went wrong");
    expect(error.correlationId).toBe("");
  });

  it("is retryable only for 502/503/504", () => {
    const e503 = parseProblemJson(PROBLEM, 503);
    expect(e503.isRetryable).toBe(true);
    const e500 = parseProblemJson({ ...PROBLEM, status: 500 }, 500);
    expect(e500.isRetryable).toBe(false);
    const e422 = parseProblemJson({ ...PROBLEM, status: 422 }, 422);
    expect(e422.isRetryable).toBe(false);
  });
});

describe("PanelErrorCard", () => {
  it("renders message, Retry, and the correlation ID", async () => {
    const onRetry = vi.fn();
    render(
      <PanelErrorCard
        message="Couldn't load analyst ratings."
        correlationId="01JGQ9ABCDEF"
        onRetry={onRetry}
      />,
    );
    expect(
      screen.getByText(/couldn't load analyst ratings/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/01JGQ9ABCDEF/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(onRetry).toHaveBeenCalledOnce();
  });

  it("renders without a Retry button when none is offered", () => {
    render(<PanelErrorCard message="Boom" correlationId="abc" />);
    expect(
      screen.queryByRole("button", { name: /retry/i }),
    ).not.toBeInTheDocument();
  });
});

describe("RouteErrorBoundary", () => {
  function ThrowingChild(): never {
    throw new Error("page exploded");
  }

  it("catches a throwing child and keeps the navbar", () => {
    const consoleSpy = vi
      .spyOn(console, "error")
      .mockImplementation(() => undefined);
    // The navbar sits OUTSIDE the boundary — a child throw must not take
    // it down (design §4.8 page failure).
    render(
      <div>
        <nav>Navbar</nav>
        <RouteErrorBoundary ticker="NVDA">
          <ThrowingChild />
        </RouteErrorBoundary>
      </div>,
    );
    expect(screen.getByText("Navbar")).toBeInTheDocument();
    expect(screen.getByText(/something went wrong/i)).toBeInTheDocument();
    expect(screen.getByText(/NVDA/)).toBeInTheDocument();
    consoleSpy.mockRestore();
  });

  it("offers Retry and Back to dashboard", async () => {
    const consoleSpy = vi
      .spyOn(console, "error")
      .mockImplementation(() => undefined);
    render(
      <RouteErrorBoundary ticker="NVDA">
        <ThrowingChild />
      </RouteErrorBoundary>,
    );
    expect(screen.getByRole("button", { name: /retry/i })).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /back to dashboard/i }),
    ).toBeInTheDocument();
    consoleSpy.mockRestore();
  });
});

describe("RouteErrorBoundary navigation", () => {
  it("Back to dashboard calls onBack and clears the error", async () => {
    const consoleSpy = vi
      .spyOn(console, "error")
      .mockImplementation(() => undefined);
    const onBack = vi.fn();
    let shouldThrow = true;
    function MaybeThrow(): ReactElement {
      if (shouldThrow) throw new Error("page exploded");
      return <p>Recovered page</p>;
    }
    render(
      <RouteErrorBoundary ticker="NVDA" onBack={onBack}>
        <MaybeThrow />
      </RouteErrorBoundary>,
    );
    shouldThrow = false;
    fireEvent.click(screen.getByRole("button", { name: /back to dashboard/i }));

    expect(onBack).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Recovered page")).toBeInTheDocument();
    consoleSpy.mockRestore();
  });
});

describe("fetchWithRetry", () => {
  it("retries idempotent GETs with backoff and eventually succeeds", async () => {
    let calls = 0;
    const response = new Response(JSON.stringify({ ok: true }), {
      status: 200,
    });
    const fetchMock = vi.fn(async () => {
      calls += 1;
      if (calls < 3) {
        return new Response("upstream down", { status: 503 });
      }
      return response;
    });
    const result = await fetchWithRetry("http://x/api", {
      fetchImpl: fetchMock,
      baseDelayMs: 1,
    });
    expect(calls).toBe(3);
    expect(result.status).toBe(200);
  });

  it("never retries mutations (POST)", async () => {
    const fetchMock = vi.fn(async () => new Response("nope", { status: 503 }));
    await expect(
      fetchWithRetry("http://x/api", {
        method: "POST",
        fetchImpl: fetchMock,
        baseDelayMs: 1,
      }),
    ).rejects.toThrow();
    expect(fetchMock).toHaveBeenCalledOnce();
  });

  it("does not retry 4xx client errors", async () => {
    const fetchMock = vi.fn(
      async () => new Response("bad request", { status: 422 }),
    );
    await expect(
      fetchWithRetry("http://x/api", { fetchImpl: fetchMock, baseDelayMs: 1 }),
    ).rejects.toThrow();
    expect(fetchMock).toHaveBeenCalledOnce();
  });

  it("throws ApiError carrying the correlation ID from the response", async () => {
    const fetchMock = vi.fn(
      async () =>
        new Response(JSON.stringify(PROBLEM), {
          status: 503,
          headers: {
            "content-type": "application/problem+json",
            "x-correlation-id": "01JGQ9ABCDEF",
          },
        }),
    );
    try {
      await fetchWithRetry("http://x/api", {
        fetchImpl: fetchMock,
        baseDelayMs: 1,
        maxRetries: 0,
      });
      expect.unreachable("should have thrown");
    } catch (error) {
      expect(error).toBeInstanceOf(ApiError);
      expect((error as ApiError).correlationId).toBe("01JGQ9ABCDEF");
    }
  });

  it("gives up after maxRetries and throws the last ApiError", async () => {
    const fetchMock = vi.fn(async () => new Response("down", { status: 503 }));
    await expect(
      fetchWithRetry("http://x/api", {
        fetchImpl: fetchMock,
        baseDelayMs: 1,
        maxRetries: 2,
      }),
    ).rejects.toBeInstanceOf(ApiError);
    expect(fetchMock).toHaveBeenCalledTimes(3); // 1 initial + 2 retries
  });
});

describe("stale-data banner (design §4.8 provider outage)", () => {
  it("PanelErrorCard variant=stale shows the amber last-synced banner", async () => {
    const onRetry = vi.fn();
    render(
      <PanelErrorCard
        variant="stale"
        message="Live price data is temporarily unavailable. Showing last synced data from 21 Dec, 22:04 UTC."
        correlationId="01JGQ9ABCDEF"
        onRetry={onRetry}
      />,
    );
    expect(screen.getByText(/showing last synced data/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(onRetry).toHaveBeenCalledOnce();
    await waitFor(() => expect(onRetry).toHaveBeenCalledOnce());
  });
});
