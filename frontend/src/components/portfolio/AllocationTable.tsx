/**
 * AllocationTable — the portfolio's holdings (P6.5, design §4.4).
 *
 * One row per holding: ticker, weight, sector, and fractional risk
 * contribution. Sorted by weight descending. Risk contributions are
 * labeled percentages (never color-only); a negative contribution is
 * labeled "reduces risk" since it diversifies the portfolio. An
 * interactive donut shows the weight split by holding or by sector.
 */
import { ChartPie } from "@gravity-ui/icons";
import { useMemo, useState } from "react";
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import { HELP } from "../../content/help";
import { formatWeight } from "../../lib/portfolioWizard";
import type { PortfolioHolding } from "../../api/portfolio";
import { ChartTooltip } from "../charts/ChartTooltip";
import { CHART_COLORS, prefersReducedMotion } from "../charts/chartTheme";
import { SectionCard } from "../ui/SectionCard";
import { Segmented } from "../ui/Segmented";

interface AllocationTableProps {
  holdings: PortfolioHolding[];
  /** Called when a ticker row is activated (opens the company page). */
  onOpenCompany?: (ticker: string) => void;
}

/** The fractional risk contribution as a labeled string. */
function riskLabel(rc: number): string {
  const pct = `${(rc * 100).toFixed(1)}%`;
  return rc < 0 ? `${pct} (reduces risk)` : pct;
}

const colorAt = (i: number) =>
  CHART_COLORS[i % CHART_COLORS.length] ?? "var(--accent)";

/** The allocation table. */
export function AllocationTable({
  holdings,
  onOpenCompany,
}: AllocationTableProps) {
  const [view, setView] = useState<"holding" | "sector">("holding");
  const [active, setActive] = useState<number | null>(null);
  const sorted = useMemo(
    () => [...holdings].sort((a, b) => b.weight - a.weight),
    [holdings],
  );
  const colorByTicker = new Map(sorted.map((h, i) => [h.ticker, colorAt(i)]));
  const maxWeight = Math.max(0.0001, ...sorted.map((h) => h.weight));
  const maxRisk = Math.max(
    0.0001,
    ...sorted.map((h) => Math.abs(h.risk_contribution)),
  );

  const donut = useMemo(() => {
    if (view === "holding")
      return sorted.map((h) => ({ name: h.ticker, value: h.weight }));
    const bySector = new Map<string, number>();
    for (const h of sorted)
      bySector.set(
        h.sector ?? "N/A",
        (bySector.get(h.sector ?? "N/A") ?? 0) + h.weight,
      );
    return [...bySector.entries()]
      .map(([name, value]) => ({ name, value }))
      .sort((a, b) => b.value - a.value);
  }, [sorted, view]);

  const focus = active !== null ? donut[active] : null;

  return (
    <section aria-label="Portfolio allocation">
      <SectionCard
        title="Allocation"
        as="h3"
        icon={<ChartPie className="size-4.5" />}
        help={HELP.allocationTable}
        actions={
          <Segmented
            aria-label="Group allocation by"
            value={view}
            options={[
              { value: "holding", label: "Holdings" },
              { value: "sector", label: "Sectors" },
            ]}
            onChange={(v) => {
              setView(v);
              setActive(null);
            }}
          />
        }
      >
        <div className="grid gap-6 lg:grid-cols-5">
          <div className="relative lg:col-span-2" aria-hidden="true">
            <ResponsiveContainer width="100%" height={240}>
              <PieChart>
                <Pie
                  data={donut}
                  dataKey="value"
                  nameKey="name"
                  innerRadius="62%"
                  outerRadius="92%"
                  paddingAngle={2}
                  cornerRadius={5}
                  stroke="none"
                  isAnimationActive={!prefersReducedMotion()}
                  onMouseEnter={(_, i) => setActive(i)}
                  onMouseLeave={() => setActive(null)}
                >
                  {donut.map((d, i) => (
                    <Cell
                      key={d.name}
                      fill={colorAt(i)}
                      opacity={active === null || active === i ? 1 : 0.3}
                    />
                  ))}
                </Pie>
                <Tooltip
                  content={
                    <ChartTooltip
                      valueFormatter={(v) =>
                        typeof v === "number" ? formatWeight(v) : String(v)
                      }
                    />
                  }
                />
              </PieChart>
            </ResponsiveContainer>
            <div className="pointer-events-none absolute inset-0 grid place-items-center">
              <div className="text-center">
                <div className="num text-xl font-semibold">
                  {focus ? formatWeight(focus.value) : donut.length}
                </div>
                <div className="text-muted max-w-24 truncate text-[10px] uppercase">
                  {focus
                    ? focus.name
                    : view === "holding"
                      ? "holdings"
                      : "sectors"}
                </div>
              </div>
            </div>
          </div>

          <div className="overflow-x-auto lg:col-span-3">
            <table data-testid="allocation-table" className="fa-table">
              <thead>
                <tr>
                  <th scope="col">Ticker</th>
                  <th scope="col">Weight</th>
                  <th scope="col">Sector</th>
                  <th scope="col">Share of risk</th>
                </tr>
              </thead>
              <tbody>
                {sorted.map((holding) => (
                  <tr key={holding.ticker} className="fa-row-hover">
                    <td>
                      <span className="flex items-center gap-2">
                        <span
                          className="size-2.5 shrink-0 rounded-full"
                          style={{
                            background: colorByTicker.get(holding.ticker),
                          }}
                          aria-hidden="true"
                        />
                        {onOpenCompany ? (
                          <button
                            type="button"
                            onClick={() => onOpenCompany(holding.ticker)}
                            className="text-accent font-semibold underline-offset-2 hover:underline"
                          >
                            {holding.ticker}
                          </button>
                        ) : (
                          <span className="font-semibold">
                            {holding.ticker}
                          </span>
                        )}
                      </span>
                    </td>
                    <td className="num">
                      <div className="flex items-center gap-2">
                        <span className="w-12 font-medium">
                          {formatWeight(holding.weight)}
                        </span>
                        <span
                          className="bg-surface-tertiary hidden h-1.5 w-16 overflow-hidden rounded-full sm:block"
                          aria-hidden="true"
                        >
                          <span
                            className="bg-accent block h-full rounded-full"
                            style={{
                              width: `${(holding.weight / maxWeight) * 100}%`,
                            }}
                          />
                        </span>
                      </div>
                    </td>
                    <td className="text-muted">{holding.sector ?? "N/A"}</td>
                    <td className="num">
                      <div className="flex items-center gap-2">
                        <span
                          className={
                            holding.risk_contribution < 0 ? "text-success" : ""
                          }
                        >
                          {riskLabel(holding.risk_contribution)}
                        </span>
                        <span
                          className="bg-surface-tertiary hidden h-1.5 w-12 overflow-hidden rounded-full sm:block"
                          aria-hidden="true"
                        >
                          <span
                            className="block h-full rounded-full"
                            style={{
                              width: `${(Math.abs(holding.risk_contribution) / maxRisk) * 100}%`,
                              background:
                                holding.risk_contribution < 0
                                  ? "var(--success)"
                                  : "var(--warning)",
                            }}
                          />
                        </span>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </SectionCard>
    </section>
  );
}
