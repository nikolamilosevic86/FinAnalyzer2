/**
 * Shared chart kit tests (P2.9, design §4.5.1).
 *
 * ChartCard renders the five chrome elements (title / as-of chip /
 * HowToRead help / skeleton / error+retry); DataTableFallback exposes the
 * underlying points as a visually-hidden table; LTTB downsampling keeps
 * full fidelity in tooltips.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ChartCard } from "../../components/charts/ChartCard";
import { ChartErrorBoundary } from "../../components/charts/ChartErrorBoundary";
import { DataTableFallback } from "../../components/charts/DataTableFallback";
import { lttbDownsample } from "../../components/charts/downsample";

const POINTS = [
  { date: "2026-01-01", value: 100 },
  { date: "2026-02-01", value: 105 },
  { date: "2026-03-01", value: 103 },
];

describe("ChartCard chrome", () => {
  it("renders title, as-of chip, and HowToRead help", () => {
    render(
      <ChartCard
        title="Price history"
        asOf="2026-12-21"
        howToRead="The line shows the adjusted close price."
        points={POINTS}
        xKey="date"
        yKey="value"
      />,
    );
    expect(
      screen.getByRole("heading", { name: "Price history" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/as of 2026-12-21/i)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /how to read/i }),
    ).toBeInTheDocument();
  });

  it("shows the ARIA label on the chart region", () => {
    render(
      <ChartCard
        title="Price history"
        asOf="2026-12-21"
        points={POINTS}
        xKey="date"
        yKey="value"
        ariaLabel="Price history for Apple"
      />,
    );
    expect(
      screen.getByRole("img", { name: "Price history for Apple" }),
    ).toBeInTheDocument();
  });

  it("shows a loading skeleton while data is pending", () => {
    render(
      <ChartCard
        title="Price history"
        asOf={null}
        points={null}
        xKey="date"
        yKey="value"
        isLoading
      />,
    );
    expect(screen.getByTestId("chart-skeleton")).toBeInTheDocument();
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
  });

  it("shows empty-state text when there is no data", () => {
    render(
      <ChartCard
        title="Price history"
        asOf={null}
        points={[]}
        xKey="date"
        yKey="value"
      />,
    );
    expect(screen.getByText(/no data available/i)).toBeInTheDocument();
  });

  it("shows an error state with a working Retry button", async () => {
    const onRetry = vi.fn();
    render(
      <ChartCard
        title="Price history"
        asOf={null}
        points={null}
        xKey="date"
        yKey="value"
        error="Price data is temporarily unavailable."
        onRetry={onRetry}
      />,
    );
    expect(screen.getByText(/temporarily unavailable/i)).toBeInTheDocument();
    const retry = screen.getByRole("button", { name: /retry/i });
    await userEvent.click(retry);
    expect(onRetry).toHaveBeenCalledOnce();
  });

  it("renders the HowToRead popover content on click", async () => {
    render(
      <ChartCard
        title="Price history"
        asOf="2026-12-21"
        howToRead="Adjusted close handles splits and dividends."
        points={POINTS}
        xKey="date"
        yKey="value"
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: /how to read/i }));
    expect(
      await screen.findByText(/adjusted close handles splits/i),
    ).toBeInTheDocument();
  });
});

describe("DataTableFallback", () => {
  it("exposes the underlying points as a visually-hidden table", () => {
    render(
      <DataTableFallback
        caption="Price history"
        points={POINTS}
        xKey="date"
        yKey="value"
      />,
    );
    const table = screen.getByRole("table", { hidden: true });
    expect(table).toHaveClass("sr-only");
    expect(screen.getAllByRole("row", { hidden: true })).toHaveLength(
      POINTS.length + 1,
    );
  });
});

describe("LTTB downsampling", () => {
  it("keeps the first and last points", () => {
    const series = Array.from({ length: 1000 }, (_, i) => ({
      date: `d${i}`,
      value: Math.sin(i / 50) * 100,
    }));
    const down = lttbDownsample(series, 100, "value");
    expect(down[0]).toEqual(series[0]);
    expect(down[down.length - 1]).toEqual(series[series.length - 1]);
  });

  it("returns the original series when shorter than the target", () => {
    const down = lttbDownsample(POINTS, 100, "value");
    expect(down).toEqual(POINTS);
  });

  it("respects prefers-reduced-motion via data attribute", () => {
    // The setup stub reports matches: false → attribute is "false"; the
    // component reads the media query at render time (no CSS animation).
    render(
      <ChartCard
        title="Price"
        asOf="2026-12-21"
        points={POINTS}
        xKey="date"
        yKey="value"
      />,
    );
    const region = screen.getByRole("img");
    expect(region).toHaveAttribute("data-reduced-motion", "false");
  });
});

describe("ChartErrorBoundary", () => {
  function ThrowingChild(): never {
    throw new Error("chart exploded");
  }

  it("catches a throwing child and offers Retry", async () => {
    const consoleSpy = vi
      .spyOn(console, "error")
      .mockImplementation(() => undefined);
    const onRetry = vi.fn();
    render(
      <ChartErrorBoundary title="Price" onRetry={onRetry}>
        <ThrowingChild />
      </ChartErrorBoundary>,
    );
    expect(screen.getByText(/couldn't render this chart/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(onRetry).toHaveBeenCalledOnce();
    consoleSpy.mockRestore();
  });

  it("renders children when nothing throws", () => {
    render(
      <ChartErrorBoundary title="Price" onRetry={vi.fn()}>
        <div>fine</div>
      </ChartErrorBoundary>,
    );
    expect(screen.getByText("fine")).toBeInTheDocument();
  });
});

describe("Recharts-only rule", () => {
  it("ChartCard renders a Recharts-backed svg region", async () => {
    // jsdom gives ResponsiveContainer a zero-size box; Recharts still
    // mounts the svg once it observes a size. Give it a fixed size first.
    vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(600);
    vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(256);
    render(
      <ChartCard
        title="Price"
        asOf="2026-12-21"
        points={POINTS}
        xKey="date"
        yKey="value"
      />,
    );
    await waitFor(
      () => {
        expect(screen.getByRole("img").querySelector("svg")).not.toBeNull();
      },
      { timeout: 3000 },
    );
  });
});
