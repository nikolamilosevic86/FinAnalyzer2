/**
 * MlPanel tests: empty state, running state, verdicts per model status,
 * the use-the-model switches (PUT bodies) and dashboard integration.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { MlModel, MlStatus } from "../../api/ml";
import type { PipelineStatus } from "../../api/pipeline";
import { HELP } from "../../content/help";
import { DashboardPage } from "../../pages/DashboardPage";
import { MlPanel } from "./MlPanel";

function makeRun(overrides: Partial<PipelineStatus> = {}): PipelineStatus {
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

function makeModel(overrides: Partial<MlModel> = {}): MlModel {
  return {
    trained_at: "2026-12-24T10:00:00Z",
    model_name: "gradient_boosting",
    model_version: "v3",
    status: "ok",
    passed_gate: true,
    gate_auc: 0.65,
    mean_auc: 0.71,
    rows_train: 12345,
    tickers_scored: 480,
    positive_rate: 0.523,
    reason: null,
    folds: [
      {
        train_year: 2018,
        test_year: 2019,
        auc: 0.7,
        accuracy: 0.6,
        precision: 0.6,
        recall: 0.5,
        n_train: 1000,
        n_test: 400,
      },
      {
        train_year: 2019,
        test_year: 2020,
        auc: null,
        accuracy: null,
        precision: null,
        recall: null,
        n_train: 1400,
        n_test: 300,
      },
    ],
    feature_importance: [
      { feature: "momentum_12m", importance: 0.31 },
      { feature: "roe", importance: 0.12 },
    ],
    ...overrides,
  };
}

/** Fields added by the v2 model; absent in older stored reports. */
const V2_FIELDS: Partial<MlModel> = {
  model_name: "random_forest",
  model_version: "v2",
  gate_auc: 0.53,
  gate: { min_mean_auc: 0.53, min_win_share: 0.7, min_mean_spread: 0 },
  mean_auc: 0.556,
  win_share: 0.8,
  mean_spread: -0.004,
  label_definition: "1-year total return ≥ 10%",
  training_population:
    "S&P 500 members at each month-end (point-in-time), monthly snapshots since 2010",
  feature_set_version: "features-v2",
  feature_count: 42,
  folds: [
    {
      train_year: 2018,
      test_year: 2019,
      auc: 0.56,
      accuracy: 0.6,
      precision: 0.6,
      recall: 0.5,
      n_train: 1000,
      n_test: 400,
      top_bottom_spread: 0.042,
      months: 12,
    },
    {
      train_year: 2019,
      test_year: 2020,
      auc: 0.49,
      accuracy: 0.5,
      precision: 0.5,
      recall: 0.5,
      n_train: 1400,
      n_test: 300,
      top_bottom_spread: null,
      months: 12,
    },
  ],
};

function makeMl(overrides: Partial<MlStatus> = {}): MlStatus {
  return {
    settings: { enabled: true, override_gate: false },
    effective: false,
    effective_reason: "No model has been trained yet.",
    model: null,
    run: makeRun(),
    ...overrides,
  };
}

const RUNNING_STAGES: PipelineStatus["stages"] = [
  {
    name: "prices",
    label: "Prices",
    status: "running",
    done: 40,
    total: 100,
    failed: 0,
  },
  {
    name: "ml",
    label: "ML training",
    status: "pending",
    done: 0,
    total: 0,
    failed: 0,
  },
];

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status });
}

const EMPTY_RANKING = {
  run_id: "",
  computed_at: "2026-12-22T00:00:00Z",
  total: 0,
  page: 1,
  page_size: 50,
  rows: [],
};

interface Stub {
  fetchMock: ReturnType<typeof vi.fn>;
  calls: (method: string) => { url: string; body: unknown }[];
}

function stubApi(
  ml: MlStatus,
  options: { postResponse?: () => Response } = {},
): Stub {
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.includes("/api/v1/ml")) {
      if (init?.method === "POST") {
        return Promise.resolve(
          options.postResponse?.() ?? json(makeRun({ state: "running" }), 202),
        );
      }
      if (init?.method === "PUT") {
        const body = JSON.parse(String(init.body)) as MlStatus["settings"];
        return Promise.resolve(json({ ...ml, settings: body }));
      }
      return Promise.resolve(json(ml));
    }
    if (url.includes("/api/v1/pipeline")) {
      return Promise.resolve(json(makeRun()));
    }
    if (url.includes("/ranking")) {
      return Promise.resolve(json(EMPTY_RANKING));
    }
    return Promise.resolve(json({}, 404));
  });
  vi.stubGlobal("fetch", fetchMock);
  return {
    fetchMock,
    calls: (method) =>
      fetchMock.mock.calls
        .filter(
          ([, init]) => (init as RequestInit | undefined)?.method === method,
        )
        .map(([url, init]) => ({
          url: String(url),
          body:
            (init as RequestInit).body === undefined
              ? undefined
              : JSON.parse(String((init as RequestInit).body)),
        })),
  };
}

function renderWithClient(ui: ReactElement): void {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("MlPanel", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("explains the initialise step and offers it when no model exists", async () => {
    stubApi(makeMl());
    renderWithClient(<MlPanel />);
    expect(
      await screen.findByRole("button", { name: "Initialize ML model" }),
    ).toBeEnabled();
    expect(screen.getByText(HELP.mlEmptyState)).toBeVisible();
    expect(screen.queryByText(/AUC/)).toBeNull();
  });

  it("starts the initialise run and shows the Stop button", async () => {
    const api = stubApi(makeMl());
    renderWithClient(<MlPanel />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Initialize ML model" }),
    );
    await waitFor(() =>
      expect(api.calls("POST").map((c) => c.url)).toEqual([
        "/api/v1/ml/initialize",
      ]),
    );
    expect(await screen.findByRole("button", { name: "Stop" })).toBeVisible();
  });

  it("shows progress, stages and Stop while the run is active", async () => {
    const api = stubApi(
      makeMl({
        run: makeRun({
          state: "running",
          progress: 0.42,
          current_stage: "prices",
          message: "Downloading prices",
          stages: RUNNING_STAGES,
        }),
      }),
    );
    renderWithClient(<MlPanel />);
    const bar = await screen.findByRole("progressbar", {
      name: /ML initialization progress/i,
    });
    expect(bar).toHaveAttribute("aria-valuenow", "42");
    expect(screen.getByText(/Downloading prices/)).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Initialize ML model" }),
    ).toBeNull();
    await userEvent.click(
      screen.getByRole("button", { name: /show details/i }),
    );
    const items = within(
      screen.getByRole("list", { name: /ML initialization stages/i }),
    ).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[1]).toHaveTextContent("ML training");
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    await waitFor(() =>
      expect(api.calls("POST").map((c) => c.url)).toEqual(["/api/v1/ml/stop"]),
    );
  });

  it("shows a short inline message when initialize returns 409", async () => {
    stubApi(makeMl(), {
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
    renderWithClient(<MlPanel />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Initialize ML model" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A run is already active.",
    );
  });

  it("shows the passed verdict, AUC against the gate and the key numbers", async () => {
    stubApi(
      makeMl({
        model: makeModel(),
        effective: true,
        effective_reason: "The model passed the quality gate.",
      }),
    );
    renderWithClient(<MlPanel />);
    expect(await screen.findByText("Passed quality gate")).toBeVisible();
    expect(screen.getByText(/AUC 0\.71 · gate 0\.65/)).toBeVisible();
    expect(screen.getByText("12,345")).toBeVisible();
    expect(screen.getByText("480")).toBeVisible();
    expect(screen.getByText("52.3%")).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Re-train ML model" }),
    ).toBeEnabled();
    expect(screen.getByText("In use")).toBeVisible();
    expect(
      screen.getByText(/The model passed the quality gate\./),
    ).toBeVisible();
    expect(
      screen.queryByRole("switch", { name: /even though it is below/i }),
    ).toBeNull();
  });

  it("charts AUC per year with an accessible label and N/A for single-class years", async () => {
    stubApi(makeMl({ model: makeModel() }));
    renderWithClient(<MlPanel />);
    expect(
      await screen.findByRole("img", { name: /AUC per test year/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/2020: N\/A — single-class test year/),
    ).toBeVisible();
  });

  it("lists the feature importances with labels and numbers", async () => {
    stubApi(makeMl({ model: makeModel() }));
    renderWithClient(<MlPanel />);
    const list = await screen.findByRole("list", {
      name: /top features by importance/i,
    });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("momentum_12m");
    expect(items[0]).toHaveTextContent("31.0%");
  });

  it("shows a warning verdict and the override switch below the gate", async () => {
    stubApi(
      makeMl({
        model: makeModel({
          status: "below_gate",
          passed_gate: false,
          mean_auc: 0.54,
          reason: "Mean AUC 0.54 is below the 0.65 gate.",
        }),
        effective_reason: "Below the quality gate.",
      }),
    );
    renderWithClient(<MlPanel />);
    expect(await screen.findByText("Below quality gate")).toBeVisible();
    expect(screen.getByText(/AUC 0\.54 · gate 0\.65/)).toBeVisible();
    expect(screen.getByText("Not used")).toBeVisible();
    expect(
      screen.getByRole("switch", { name: /even though it is below/i }),
    ).not.toBeChecked();
  });

  it("PUTs the new setting when the main switch is toggled", async () => {
    const api = stubApi(makeMl({ model: makeModel() }));
    renderWithClient(<MlPanel />);
    const toggle = await screen.findByRole("switch", {
      name: /use the ML model in the ranking/i,
    });
    expect(toggle).toBeChecked();
    await userEvent.click(toggle);
    await waitFor(() =>
      expect(api.calls("PUT")).toEqual([
        {
          url: "/api/v1/ml/settings",
          body: { enabled: false, override_gate: false },
        },
      ]),
    );
  });

  it("PUTs override_gate when the override switch is toggled", async () => {
    const api = stubApi(
      makeMl({
        model: makeModel({ status: "below_gate", passed_gate: false }),
      }),
    );
    renderWithClient(<MlPanel />);
    await userEvent.click(
      await screen.findByRole("switch", { name: /even though it is below/i }),
    );
    await waitFor(() =>
      expect(api.calls("PUT")[0]?.body).toEqual({
        enabled: true,
        override_gate: true,
      }),
    );
  });

  it("shows the skipped reason as plain text and no chart", async () => {
    stubApi(
      makeMl({
        model: makeModel({
          status: "skipped",
          passed_gate: false,
          mean_auc: null,
          reason: "Not enough <b>history</b> to train.",
          folds: [],
          feature_importance: [],
        }),
      }),
    );
    renderWithClient(<MlPanel />);
    expect(await screen.findByText("Not trained")).toBeVisible();
    expect(
      screen.getByText(/Not enough <b>history<\/b> to train\./),
    ).toBeVisible();
    expect(screen.getByText(/AUC N\/A · gate 0\.65/)).toBeVisible();
    expect(
      screen.queryByRole("img", { name: /AUC per test year/i }),
    ).toBeNull();
    expect(
      screen.queryByRole("switch", { name: /even though it is below/i }),
    ).toBeNull();
  });

  it("lists the three gate criteria with value, threshold and verdict text", async () => {
    stubApi(makeMl({ model: makeModel(V2_FIELDS) }));
    renderWithClient(<MlPanel />);
    const list = await screen.findByRole("list", {
      name: /quality gate checklist/i,
    });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent("Mean AUC");
    expect(items[0]).toHaveTextContent("0.56");
    expect(items[0]).toHaveTextContent("≥ 0.53");
    expect(items[0]).toHaveTextContent("Passed");
    expect(items[1]).toHaveTextContent("Years better than a coin flip");
    expect(items[1]).toHaveTextContent("80.0%");
    expect(items[1]).toHaveTextContent("≥ 70.0%");
    expect(items[1]).toHaveTextContent("Passed");
    expect(items[2]).toHaveTextContent("Top-vs-bottom 10% return spread");
    expect(items[2]).toHaveTextContent("-0.4%");
    expect(items[2]).toHaveTextContent("> 0.0%");
    expect(items[2]).toHaveTextContent("Failed");
  });

  it("shows N/A with a reason for gate criteria an older report lacks", async () => {
    stubApi(makeMl({ model: makeModel() }));
    renderWithClient(<MlPanel />);
    const list = await screen.findByRole("list", {
      name: /quality gate checklist/i,
    });
    const items = within(list).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("≥ 0.65");
    expect(items[0]).toHaveTextContent("Passed");
    expect(items[1]).toHaveTextContent(/N\/A — not recorded/);
    expect(items[2]).toHaveTextContent(/N\/A — not recorded/);
    expect(items[1]).not.toHaveTextContent(/Passed|Failed/);
  });

  it("explains the gate criteria with HowToRead next to each item", async () => {
    stubApi(makeMl({ model: makeModel(V2_FIELDS) }));
    renderWithClient(<MlPanel />);
    const list = await screen.findByRole("list", {
      name: /quality gate checklist/i,
    });
    const items = within(list).getAllByRole("listitem");
    await userEvent.click(
      within(items[2] as HTMLElement).getByRole("button", {
        name: "How to read this",
      }),
    );
    expect(await screen.findByText(HELP.mlSpread)).toBeVisible();
    await userEvent.keyboard("{Escape}");
    await userEvent.click(
      within(items[1] as HTMLElement).getByRole("button", {
        name: "How to read this",
      }),
    );
    expect(await screen.findByText(HELP.mlWinShare)).toBeVisible();
  });

  it("describes what the model predicts and what it was trained on", async () => {
    stubApi(makeMl({ model: makeModel(V2_FIELDS) }));
    renderWithClient(<MlPanel />);
    expect(
      await screen.findByText("Predicts: 1-year total return ≥ 10%"),
    ).toBeVisible();
    expect(
      screen.getByText(/^Trained on: S&P 500 members at each month-end/),
    ).toBeVisible();
  });

  it("shows N/A for the prediction target of an older report", async () => {
    stubApi(makeMl({ model: makeModel() }));
    renderWithClient(<MlPanel />);
    expect(
      await screen.findByText(/^Predicts: N\/A — not recorded/),
    ).toBeVisible();
    expect(screen.getByText(/^Trained on: N\/A — not recorded/)).toBeVisible();
  });

  it("includes the per-year spread in the chart label and data table", async () => {
    stubApi(makeMl({ model: makeModel(V2_FIELDS) }));
    renderWithClient(<MlPanel />);
    const chart = await screen.findByRole("img", {
      name: /AUC per test year/i,
    });
    expect(chart).toHaveAccessibleName(
      /2019 0\.56, spread \+4\.2%.*2020 0\.49, spread N\/A/,
    );
    expect(chart).toHaveAccessibleName(/quality gate 0\.53/);
    const table = screen.getByRole("table", { name: /AUC per test year/i });
    expect(table).toHaveTextContent("0.56, spread +4.2%");
  });

  it("has HowToRead help for the panel", async () => {
    stubApi(makeMl());
    renderWithClient(<MlPanel />);
    await userEvent.click(
      (
        await screen.findAllByRole("button", { name: "How to read this" })
      )[0] as HTMLElement,
    );
    expect(await screen.findByText(HELP.mlPanel)).toBeVisible();
  });

  it("renders nothing when the status cannot be loaded", async () => {
    const api = stubApi(makeMl());
    api.fetchMock.mockImplementation(() => Promise.resolve(json({}, 500)));
    renderWithClient(<MlPanel />);
    await waitFor(() => expect(api.fetchMock).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: /ML model/ })).toBeNull();
  });
});

describe("DashboardPage ML integration", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows the ML panel after the pipeline panel", async () => {
    stubApi(makeMl());
    renderWithClient(<DashboardPage onOpenCompany={() => undefined} />);
    const refresh = await screen.findByRole("button", {
      name: "Refresh all data",
    });
    const init = await screen.findByRole("button", {
      name: "Initialize ML model",
    });
    expect(
      refresh.compareDocumentPosition(init) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("omits the ML panel for the watchlist view", async () => {
    stubApi(makeMl());
    renderWithClient(
      <DashboardPage
        title="Watchlist"
        tickerFilter={["AAPL"]}
        onOpenCompany={() => undefined}
      />,
    );
    await waitFor(() => expect(screen.queryByText("Loading")).toBeNull());
    expect(
      screen.queryByRole("button", { name: "Initialize ML model" }),
    ).toBeNull();
  });
});
