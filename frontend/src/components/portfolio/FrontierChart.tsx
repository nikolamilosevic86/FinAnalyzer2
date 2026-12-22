/**
 * FrontierChart — the efficient frontier with reference markers
 * (P6.5, design §4.4). Min-vol, max-Sharpe, and the user's portfolio
 * are labeled points (never color-only); hovering shows the metrics.
 */
import { ChartLine } from "@gravity-ui/icons";
import {
  CartesianGrid,
  Line,
  ComposedChart,
  ResponsiveContainer,
  Scatter,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { HELP } from "../../content/help";
import { formatWeight, kindLabel } from "../../lib/portfolioWizard";
import type { FrontierPoint } from "../../api/portfolio";
import { AXIS_PROPS, GRID_PROPS } from "../charts/chartTheme";
import { SectionCard } from "../ui/SectionCard";

interface FrontierChartProps {
  points: FrontierPoint[];
}

const KIND_COLOR: Record<FrontierPoint["kind"], string> = {
  min_vol: "var(--chart-2)",
  max_sharpe: "var(--chart-3)",
  user: "var(--chart-1)",
};

/** The frontier chart with labeled reference markers. */
export function FrontierChart({ points }: FrontierChartProps) {
  const pct = (value: number): string => `${(value * 100).toFixed(1)}%`;
  const curve = [...points].sort((a, b) => a.exp_vol - b.exp_vol);
  return (
    <section aria-label="Efficient frontier" className="h-full">
      <SectionCard
        title="Efficient frontier"
        as="h3"
        icon={<ChartLine className="size-4.5" />}
        help={HELP.frontierChart}
        className="h-full"
      >
        <div data-testid="frontier-chart">
          <div className="mb-3 grid gap-2 sm:grid-cols-3">
            {points.map((point) => (
              <div
                key={point.kind}
                className="bg-surface-secondary/60 rounded-xl px-3 py-2 text-xs"
              >
                <div className="flex items-center gap-1.5 font-semibold">
                  <span
                    className="size-2.5 rounded-full"
                    style={{ background: KIND_COLOR[point.kind] }}
                    aria-hidden="true"
                  />
                  {kindLabel(point.kind)}
                </div>
                <div className="text-muted num mt-0.5">
                  return {pct(point.exp_return)} · vol {pct(point.exp_vol)} ·
                  Sharpe {point.sharpe.toFixed(2)}
                </div>
              </div>
            ))}
          </div>
          <ResponsiveContainer width="100%" height={260}>
            <ComposedChart
              data={curve}
              margin={{ top: 16, right: 16, bottom: 16, left: 0 }}
            >
              <CartesianGrid {...GRID_PROPS} vertical />
              <XAxis
                type="number"
                dataKey="exp_vol"
                name="Volatility"
                tickFormatter={pct}
                domain={["dataMin - 0.01", "dataMax + 0.01"]}
                {...AXIS_PROPS}
                label={{
                  value: "Expected volatility",
                  position: "insideBottom",
                  offset: -10,
                  fill: "var(--muted)",
                  fontSize: 11,
                }}
              />
              <YAxis
                type="number"
                dataKey="exp_return"
                name="Return"
                tickFormatter={pct}
                width={52}
                domain={["dataMin - 0.01", "dataMax + 0.01"]}
                {...AXIS_PROPS}
              />
              <ZAxis range={[140, 140]} />
              <Tooltip
                cursor={{ strokeDasharray: "4 4", stroke: "var(--muted)" }}
                content={({ payload }) => {
                  const point = payload?.[0]?.payload as
                    FrontierPoint | undefined;
                  if (!point) return null;
                  const top = Object.entries(point.weights)
                    .sort((a, b) => b[1] - a[1])
                    .slice(0, 5)
                    .map(
                      ([ticker, weight]) => `${ticker} ${formatWeight(weight)}`,
                    )
                    .join(", ");
                  return (
                    <div className="bg-overlay border-border/60 max-w-64 rounded-xl border px-3 py-2 text-xs shadow-lg">
                      <div className="flex items-center gap-1.5 font-semibold">
                        <span
                          className="size-2 rounded-full"
                          style={{ background: KIND_COLOR[point.kind] }}
                        />
                        {kindLabel(point.kind)}
                      </div>
                      <div className="num mt-1">
                        Return {pct(point.exp_return)} · Vol{" "}
                        {pct(point.exp_vol)} · Sharpe {point.sharpe.toFixed(2)}
                      </div>
                      <div className="text-muted mt-1">Top holdings: {top}</div>
                    </div>
                  );
                }}
              />
              <Line
                type="monotone"
                dataKey="exp_return"
                stroke="var(--accent)"
                strokeOpacity={0.35}
                strokeWidth={2}
                strokeDasharray="6 4"
                dot={false}
                activeDot={false}
                isAnimationActive={false}
                legendType="none"
                tooltipType="none"
              />
              {points.map((point) => (
                <Scatter
                  key={point.kind}
                  name={kindLabel(point.kind)}
                  data={[point]}
                  fill={KIND_COLOR[point.kind]}
                  stroke="var(--surface)"
                  strokeWidth={2}
                  isAnimationActive={false}
                  label={{
                    formatter: () => kindLabel(point.kind),
                    position: "top",
                    fontSize: 11,
                    fill: "var(--foreground)",
                    offset: 10,
                  }}
                />
              ))}
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </SectionCard>
    </section>
  );
}
