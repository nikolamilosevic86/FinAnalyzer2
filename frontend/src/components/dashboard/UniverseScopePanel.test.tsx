/**
 * UniverseScopePanel tests: shows both universe sizes, switches the scope
 * with a PUT, and explains refusals instead of failing silently.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { UniverseScopeStatus } from "../../api/universe";
import { UniverseScopePanel } from "./UniverseScopePanel";

const CORE: UniverseScopeStatus = {
  scope: "core",
  core_count: 640,
  full_count: 10387,
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type":
        status >= 400 ? "application/problem+json" : "application/json",
    },
  });
}

function stubApi(initial: UniverseScopeStatus, putStatus = 200) {
  const puts: unknown[] = [];
  const fetchMock = vi.fn((_url: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === "PUT") {
      const body = JSON.parse(String(init.body)) as { scope: "core" | "full" };
      puts.push(body);
      if (putStatus !== 200) {
        return Promise.resolve(
          json(
            {
              type: "https://finanalyzer2.dev/errors/conflict",
              title: "Conflict",
              status: putStatus,
              detail: "Wait for the running refresh to finish.",
            },
            putStatus,
          ),
        );
      }
      return Promise.resolve(json({ ...initial, scope: body.scope }));
    }
    return Promise.resolve(json(initial));
  });
  vi.stubGlobal("fetch", fetchMock);
  return { puts };
}

function renderPanel() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <UniverseScopePanel />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("UniverseScopePanel", () => {
  it("describes the core universe with both sizes", async () => {
    stubApi(CORE);
    renderPanel();

    expect(await screen.findByText(/640 companies/)).toBeInTheDocument();
    expect(screen.getByText(/10,387/)).toBeInTheDocument();
    expect(
      screen.getByRole("switch", { name: /analyse the full universe/i }),
    ).not.toBeChecked();
  });

  it("switches to the full universe", async () => {
    const { puts } = stubApi(CORE);
    renderPanel();

    await userEvent.click(
      await screen.findByRole("switch", { name: /analyse the full universe/i }),
    );

    await waitFor(() => expect(puts).toEqual([{ scope: "full" }]));
    expect(
      await screen.findByRole("switch", { name: /analyse the full universe/i }),
    ).toBeChecked();
  });

  it("explains why the scope could not change while a run is active", async () => {
    stubApi(CORE, 409);
    renderPanel();

    await userEvent.click(
      await screen.findByRole("switch", { name: /analyse the full universe/i }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /wait for the running refresh/i,
    );
  });

  it("renders nothing when the service is unavailable", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.reject(new TypeError("offline"))),
    );
    const { container } = renderPanel();

    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});
