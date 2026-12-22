/**
 * CorrelationHeatmap — pairwise correlations of the selected names
 * (P6.5, design §4.4). A grid of cells shaded by the coefficient
 * (diverging: accent for positive, success for negative); every cell
 * also shows the numeric value (never color-only). Hovering a cell
 * highlights its row and column.
 */
import { LayoutCellsLarge } from "@gravity-ui/icons";
import { useState } from "react";
import { HELP } from "../../content/help";
import type { CorrelationMatrix } from "../../api/portfolio";
import { SectionCard } from "../ui/SectionCard";

interface CorrelationHeatmapProps {
  correlation: CorrelationMatrix;
}

/** Background shade for a correlation in [−1, 1] (theme-token mix). */
function cellStyle(value: number): { background: string; color: string } {
  const magnitude = Math.min(Math.abs(value), 1);
  const base = value >= 0 ? "var(--accent)" : "var(--success)";
  const pct = Math.round(8 + magnitude * 72);
  return {
    background: `color-mix(in oklch, ${base} ${pct}%, var(--surface))`,
    color: magnitude > 0.6 ? "var(--accent-foreground)" : "var(--foreground)",
  };
}

/** The correlation heatmap. */
export function CorrelationHeatmap({ correlation }: CorrelationHeatmapProps) {
  const { tickers, matrix } = correlation;
  const [hover, setHover] = useState<[number, number] | null>(null);
  return (
    <section aria-label="Correlation heatmap" className="h-full">
      <SectionCard
        title="Correlations"
        as="h3"
        icon={<LayoutCellsLarge className="size-4.5" />}
        help={HELP.correlationHeatmap}
        className="h-full"
      >
        <div data-testid="correlation-heatmap" className="overflow-x-auto">
          <table
            className="num border-separate border-spacing-1 text-xs"
            onMouseLeave={() => setHover(null)}
          >
            <thead>
              <tr>
                <th scope="col" aria-label="Empty corner" />
                {tickers.map((ticker, j) => (
                  <th
                    key={ticker}
                    scope="col"
                    className={`px-1 py-1 font-semibold transition-colors ${hover?.[1] === j ? "text-accent" : "text-muted"}`}
                  >
                    {ticker}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {matrix.map((row, i) => (
                <tr key={tickers[i]}>
                  <th
                    scope="row"
                    className={`pr-2 text-left font-semibold transition-colors ${hover?.[0] === i ? "text-accent" : "text-muted"}`}
                  >
                    {tickers[i]}
                  </th>
                  {row.map((value, j) => {
                    const inCross =
                      hover !== null && (hover[0] === i || hover[1] === j);
                    return (
                      <td
                        key={`${i}-${j}`}
                        onMouseEnter={() => setHover([i, j])}
                        className={`min-w-12 rounded-lg px-2 py-2 text-center font-medium transition-all ${
                          hover !== null && !inCross ? "opacity-50" : ""
                        } ${hover?.[0] === i && hover?.[1] === j ? "ring-foreground/40 scale-105 ring-2" : ""}`}
                        style={cellStyle(value)}
                        aria-label={`${tickers[i]} vs ${tickers[j]}: ${value.toFixed(2)}`}
                      >
                        {value.toFixed(2)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          <div
            className="text-muted mt-3 flex items-center gap-2 text-[10px]"
            aria-hidden="true"
          >
            <span>−1</span>
            <span
              className="h-2 w-40 rounded-full"
              style={{
                background:
                  "linear-gradient(90deg, color-mix(in oklch, var(--success) 80%, var(--surface)), var(--surface-secondary), color-mix(in oklch, var(--accent) 80%, var(--surface)))",
              }}
            />
            <span>+1</span>
            <span className="ml-2">Lower = more diversification</span>
          </div>
        </div>
      </SectionCard>
    </section>
  );
}
