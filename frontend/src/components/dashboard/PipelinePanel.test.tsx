/**
 * PipelinePanel tests: buttons per state, control endpoints, progress
 * display, graceful 409/network handling, and dashboard integration.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DashboardPage } from "../../pages/DashboardPage";
import { HELP } from "../../content/help";
import type { PipelineState, PipelineStatus } from "../../api/pipeline";
import { PipelinePanel } from "./PipelinePanel";

function makeStatus(overrides: Partial<PipelineStatus> = {}): PipelineStatus {
  return {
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
    ...overrides,
  };
}

const STAGES: PipelineStatus["stages"] = [
  {
    name: "universe",
    label: "Universe",
    status: "done",
    done: 3,
    total: 3,
    failed: 3,
  },
  {
    name: "prices",
    label: "Prices",
    status: "running",
    done: 40,
    total: 100,
    failed: 2,
  },
  {
    name: "scoring",
    label: "Scoring",
    status: "pending",
    done: 0,
    total: 0,
    failed: 0,
  },
];

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status });
}

interface Stub {
  fetchMock: ReturnType<typeof vi.fn>;
  posts: () => string[];
}

function stubApi(
  status: PipelineStatus,
  options: {
    postResponse?: () => Response;
    ranking?: unknown;
    statusError?: boolean;
  } = {},
): Stub {
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.includes("/api/v1/pipeline")) {
      if (init?.method === "POST") {
        return Promise.resolve(
          options.postResponse?.() ??
            json(makeStatus({ state: "running" }), 202),
        );
      }
      return Promise.resolve(
        options.statusError ? json({}, 500) : json(status),
      );
    }
    if (url.includes("/ranking")) {
      return Promise.resolve(json(options.ranking ?? EMPTY_RANKING));
    }
    return Promise.resolve(json({}, 404));
  });
  vi.stubGlobal("fetch", fetchMock);
  return {
    fetchMock,
    posts: () =>
      fetchMock.mock.calls
        .filter(
          ([, init]) => (init as RequestInit | undefined)?.method === "POST",
        )
        .map(([url]) => String(url)),
  };
}

const EMPTY_RANKING = {
  run_id: "",
  computed_at: "2026-12-22T00:00:00Z",
  total: 0,
  page: 1,
  page_size: 50,
  rows: [],
};

const FILLED_RANKING = {
  run_id: "run-1",
  computed_at: "2026-12-22T00:00:00Z",
  total: 1,
  page: 1,
  page_size: 50,
  rows: [
    {
      ticker: "AAPL",
      name: "Apple",
      sector: "Technology",
      currency: "USD",
      score: 72.5,
      grade: "B",
      rank: 1,
      pillars: { value: 80 },
    },
  ],
};

function renderWithClient(ui: ReactElement): void {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("PipelinePanel", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it.each(["idle", "completed", "stopped", "failed"] as PipelineState[])(
    "offers 'Refresh all data' when the state is %s",
    async (state) => {
      stubApi(makeStatus({ state }));
      renderWithClient(<PipelinePanel />);
      expect(
        await screen.findByRole("button", { name: "Refresh all data" }),
      ).toBeEnabled();
      expect(screen.queryByRole("progressbar")).toBeNull();
    },
  );

  it("starts a run when 'Refresh all data' is pressed", async () => {
    const api = stubApi(makeStatus());
    renderWithClient(<PipelinePanel />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Refresh all data" }),
    );
    await waitFor(() =>
      expect(api.posts()).toEqual(["/api/v1/pipeline/start"]),
    );
    expect(await screen.findByRole("button", { name: "Pause" })).toBeVisible();
  });

  it("shows Pause and Stop plus progress while running", async () => {
    stubApi(
      makeStatus({
        state: "running",
        progress: 0.42,
        current_stage: "prices",
        message: "Fetching prices 40/100",
        stages: STAGES,
      }),
    );
    renderWithClient(<PipelinePanel />);
    expect(await screen.findByRole("button", { name: "Pause" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Stop" })).toBeEnabled();
    expect(
      screen.queryByRole("button", { name: "Refresh all data" }),
    ).toBeNull();
    const bar = screen.getByRole("progressbar", { name: /refresh progress/i });
    expect(bar).toHaveAttribute("aria-valuenow", "42");
    expect(screen.getByText(/Fetching prices 40\/100/)).toBeVisible();
  });

  it("lists every stage with a text status, counts and failures", async () => {
    stubApi(makeStatus({ state: "running", progress: 0.4, stages: STAGES }));
    renderWithClient(<PipelinePanel />);
    await userEvent.click(
      await screen.findByRole("button", { name: /show details/i }),
    );
    const list = screen.getByRole("list", { name: /pipeline stages/i });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent("Universe");
    expect(items[0]).toHaveTextContent("Done");
    expect(items[1]).toHaveTextContent("Prices");
    expect(items[1]).toHaveTextContent("Running");
    expect(items[1]).toHaveTextContent("40/100");
    expect(items[1]).not.toHaveTextContent("failed");
    expect(items[0]).toHaveTextContent("3 failed");
    expect(items[2]).toHaveTextContent("Pending");
  });

  it("summarises every running stage when stages run in parallel", async () => {
    stubApi(
      makeStatus({
        state: "running",
        progress: 0.3,
        current_stage: null,
        stages: [
          {
            name: "prices",
            label: "Prices",
            status: "running",
            done: 120,
            total: 576,
            failed: 4,
          },
          {
            name: "statements",
            label: "Statements",
            status: "running",
            done: 80,
            total: 576,
            failed: 0,
          },
          {
            name: "news",
            label: "News",
            status: "pending",
            done: 0,
            total: 0,
            failed: 0,
          },
        ],
      }),
    );
    renderWithClient(<PipelinePanel />);
    expect(
      await screen.findByText("Prices 120/576 · Statements 80/576"),
    ).toBeVisible();
    expect(screen.queryByText(/News/)).toBeNull();
    expect(screen.queryByText(/failed/)).toBeNull();
  });

  it("falls back to the current stage when no stage is marked running", async () => {
    stubApi(
      makeStatus({
        state: "running",
        progress: 0.3,
        current_stage: "scoring",
        stages: [
          {
            name: "scoring",
            label: "Scoring",
            status: "pending",
            done: 0,
            total: 0,
            failed: 0,
          },
        ],
      }),
    );
    renderWithClient(<PipelinePanel />);
    expect(await screen.findByText("Scoring")).toBeVisible();
  });

  it("offers Resume and Stop when paused", async () => {
    const api = stubApi(makeStatus({ state: "paused", progress: 0.3 }));
    renderWithClient(<PipelinePanel />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Resume" }),
    );
    await waitFor(() =>
      expect(api.posts()).toEqual(["/api/v1/pipeline/resume"]),
    );
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
  });

  it("pauses and stops through their endpoints", async () => {
    const api = stubApi(makeStatus({ state: "running", progress: 0.1 }), {
      postResponse: () => json(makeStatus({ state: "running" })),
    });
    renderWithClient(<PipelinePanel />);
    await userEvent.click(await screen.findByRole("button", { name: "Pause" }));
    await waitFor(() => expect(api.posts()).toHaveLength(1));
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(api.posts()).toHaveLength(2));
    expect(api.posts()).toEqual([
      "/api/v1/pipeline/pause",
      "/api/v1/pipeline/stop",
    ]);
  });

  it("disables the controls with an explanation while pausing", async () => {
    stubApi(makeStatus({ state: "pausing", progress: 0.2 }));
    renderWithClient(<PipelinePanel />);
    expect(
      await screen.findByRole("button", { name: "Pausing…" }),
    ).toBeDisabled();
    expect(screen.getByRole("button", { name: "Stop" })).toBeDisabled();
    expect(screen.getByText(/finishes the current batch/i)).toBeVisible();
  });

  it("disables the controls with an explanation while stopping", async () => {
    stubApi(makeStatus({ state: "stopping", progress: 0.2 }));
    renderWithClient(<PipelinePanel />);
    expect(
      await screen.findByRole("button", { name: "Stopping…" }),
    ).toBeDisabled();
    expect(screen.getByText(/finishes the current batch/i)).toBeVisible();
  });

  it.each([
    ["completed", /last run completed/i],
    ["stopped", /last run stopped/i],
    ["failed", /last run failed/i],
  ] as const)("summarises the last run when %s", async (state, pattern) => {
    stubApi(
      makeStatus({
        state,
        last_error: state === "failed" ? "Provider down" : null,
      }),
    );
    renderWithClient(<PipelinePanel />);
    expect(await screen.findByText(pattern)).toBeVisible();
  });

  it("shows the failure reason as plain text", async () => {
    stubApi(
      makeStatus({ state: "failed", last_error: "<b>Provider</b> down" }),
    );
    renderWithClient(<PipelinePanel />);
    expect(await screen.findByText(/<b>Provider<\/b> down/)).toBeVisible();
  });

  it("shows a short inline message when start returns 409", async () => {
    stubApi(makeStatus(), {
      postResponse: () =>
        json(
          {
            type: "https://finanalyzer2.dev/errors/conflict",
            title: "Conflict",
            detail: "A run is already active.",
            status: 409,
          },
          409,
        ),
    });
    renderWithClient(<PipelinePanel />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Refresh all data" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A run is already active.",
    );
    expect(
      screen.getByRole("button", { name: "Refresh all data" }),
    ).toBeEnabled();
  });

  it("renders nothing when the status query fails", async () => {
    const api = stubApi(makeStatus(), { statusError: true });
    renderWithClient(<PipelinePanel />);
    await waitFor(() => expect(api.fetchMock).toHaveBeenCalled());
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: "Refresh all data" }),
      ).toBeNull(),
    );
    expect(screen.queryByRole("button", { name: "Pause" })).toBeNull();
  });

  it("has a HowToRead affordance", async () => {
    stubApi(makeStatus());
    renderWithClient(<PipelinePanel />);
    await userEvent.click(
      await screen.findByRole("button", { name: "How to read this" }),
    );
    expect(await screen.findByText(HELP.pipeline)).toBeVisible();
  });
});

describe("DashboardPage pipeline integration", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows the panel on the 'no scoring run yet' empty state", async () => {
    stubApi(makeStatus());
    renderWithClient(<DashboardPage onOpenCompany={() => undefined} />);
    expect(await screen.findByText(HELP.noScoringRunTitle)).toBeVisible();
    expect(
      await screen.findByRole("button", { name: "Refresh all data" }),
    ).toBeVisible();
    expect(screen.getByText(HELP.noScoringRunCommand)).toBeVisible();
  });

  it("shows the panel above a populated ranking", async () => {
    stubApi(makeStatus(), { ranking: FILLED_RANKING });
    renderWithClient(<DashboardPage onOpenCompany={() => undefined} />);
    expect(await screen.findByText("Apple")).toBeVisible();
    expect(
      await screen.findByRole("button", { name: "Refresh all data" }),
    ).toBeVisible();
  });

  it("shows the panel when the ranking fails to load", async () => {
    const api = stubApi(makeStatus());
    api.fetchMock.mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);
      return Promise.resolve(
        url.includes("/pipeline") ? json(makeStatus()) : json({}, 500),
      );
    });
    renderWithClient(<DashboardPage onOpenCompany={() => undefined} />);
    expect(
      await screen.findByRole("button", { name: "Refresh all data" }),
    ).toBeVisible();
  });

  it("omits the panel for the watchlist view", async () => {
    const api = stubApi(makeStatus(), { ranking: FILLED_RANKING });
    renderWithClient(
      <DashboardPage
        title="Watchlist"
        tickerFilter={["AAPL"]}
        onOpenCompany={() => undefined}
      />,
    );
    expect(await screen.findByText("Apple")).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Refresh all data" }),
    ).toBeNull();
    expect(
      api.fetchMock.mock.calls.some(([url]) =>
        String(url).includes("/pipeline"),
      ),
    ).toBe(false);
  });

  it("omits the panel for an empty watchlist", async () => {
    stubApi(makeStatus());
    renderWithClient(
      <DashboardPage
        title="Watchlist"
        tickerFilter={[]}
        emptyMessage="Your watchlist is empty."
        onOpenCompany={() => undefined}
      />,
    );
    expect(await screen.findByText("Your watchlist is empty.")).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Refresh all data" }),
    ).toBeNull();
  });
});
