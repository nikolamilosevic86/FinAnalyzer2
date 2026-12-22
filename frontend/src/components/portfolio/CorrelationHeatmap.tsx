/**
 * CorrelationHeatmap — pairwise correlations of the selected names
 * (P6.5, design §4.4). A CSS grid of cells shaded by the coefficient;
 * every cell also shows the numeric value (never color-only).
 */
import { HELP } from "../../content/help";
import { HowToRead } from "../charts/HowToRead";
import type { CorrelationMatrix } from "../../api/portfolio";

interface CorrelationHeatmapProps {
  correlation: CorrelationMatrix;
}

/** Background shade for a correlation in [−1, 1] (theme-token alpha). */
function cellClass(value: number): string {
  const magnitude = Math.min(Math.abs(value), 1);
  if (magnitude < 0.2) return "bg-default-100";
  if (magnitude < 0.4) return "bg-primary-100";
  if (magnitude < 0.6) return "bg-primary-200";
  return "bg-primary-300";
}

/** The correlation heatmap. */
export function CorrelationHeatmap({ correlation }: CorrelationHeatmapProps) {
  const { tickers, matrix } = correlation;
  return (
    <section
      aria-label="Correlation heatmap"
      className="rounded-large border-1 border-default-200 bg-content1 p-4 shadow-small"
    >
      <header className="mb-2 flex items-center justify-between gap-2">
        <h3 className="text-medium font-medium">Correlations</h3>
        <HowToRead text={HELP.correlationHeatmap} />
      </header>
      <div data-testid="correlation-heatmap" className="overflow-x-auto">
        <table className="text-tiny tabular-nums">
          <thead>
            <tr>
              <th scope="col" aria-label="Empty corner" />
              {tickers.map((ticker) => (
                <th key={ticker} scope="col" className="px-2 py-1 font-medium">
                  {ticker}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {matrix.map((row, i) => (
              <tr key={tickers[i]}>
                <th scope="row" className="px-2 py-1 text-left font-medium">
                  {tickers[i]}
                </th>
                {row.map((value, j) => (
                  <td
                    key={`${i}-${j}`}
                    className={`${cellClass(value)} px-2 py-1 text-center`}
                    aria-label={`${tickers[i]} vs ${tickers[j]}: ${value.toFixed(2)}`}
                  >
                    {value.toFixed(2)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
