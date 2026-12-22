/**
 * FrontierChart — the efficient frontier with reference markers
 * (P6.5, design §4.4). Min-vol, max-Sharpe, and the user's portfolio
 * are labeled points (never color-only); hovering shows the metrics.
 */
import {
  CartesianGrid,
  ReferenceDot,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { HELP } from "../../content/help";
import { HowToRead } from "../charts/HowToRead";
import { formatWeight, kindLabel } from "../../lib/portfolioWizard";
import type { FrontierPoint } from "../../api/portfolio";

interface FrontierChartProps {
  points: FrontierPoint[];
}

/** The frontier chart with labeled reference markers. */
export function FrontierChart({ points }: FrontierChartProps) {
  const pct = (value: number): string => `${(value * 100).toFixed(1)}%`;
  return (
    <section
      aria-label="Efficient frontier"
      className="rounded-large border-1 border-default-200 bg-content1 p-4 shadow-small"
    >
      <header className="mb-2 flex items-center justify-between gap-2">
        <h3 className="text-medium font-medium">Efficient frontier</h3>
        <HowToRead text={HELP.frontierChart} />
      </header>
      <div data-testid="frontier-chart">
        <div className="mb-2 flex flex-wrap gap-3 text-tiny text-default-600">
          {points.map((point) => (
            <span key={point.kind} className="rounded-small bg-default-100 px-2 py-0.5">
              {kindLabel(point.kind)}: return {pct(point.exp_return)} · vol {pct(point.exp_vol)} ·
              Sharpe {point.sharpe.toFixed(2)}
            </span>
          ))}
        </div>
        <ResponsiveContainer width="100%" height={260}>
          <ScatterChart margin={{ top: 8, right: 16, bottom: 16, left: 8 }}>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis
              type="number"
              dataKey="exp_vol"
              name="Volatility"
              tickFormatter={pct}
              label={{ value: "Expected volatility", position: "insideBottom", offset: -8 }}
            />
            <YAxis
              type="number"
              dataKey="exp_return"
              name="Return"
              tickFormatter={pct}
              width={60}
            />
            <ZAxis range={[60, 60]} />
            <Tooltip
              content={({ payload }) => {
                const point = payload?.[0]?.payload as FrontierPoint | undefined;
                if (!point) return null;
                const top = Object.entries(point.weights)
                  .sort((a, b) => b[1] - a[1])
                  .slice(0, 5)
                  .map(([ticker, weight]) => `${ticker} ${formatWeight(weight)}`)
                  .join(", ");
                return (
                  <div className="rounded-small border-1 border-default-200 bg-content1 p-2 text-tiny shadow-small">
                    <div className="font-medium">{kindLabel(point.kind)}</div>
                    <div>Return {pct(point.exp_return)} · Vol {pct(point.exp_vol)}</div>
                    <div>Top holdings: {top}</div>
                  </div>
                );
              }}
            />
            <Scatter data={points} fill="var(--heroui-primary)" />
            {points.map((point) => (
              <ReferenceDot
                key={point.kind}
                x={point.exp_vol}
                y={point.exp_return}
                r={6}
                fill="var(--heroui-primary)"
                label={{ value: kindLabel(point.kind), position: "top", fontSize: 11 }}
              />
            ))}
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}
