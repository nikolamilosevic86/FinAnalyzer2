/**
 * AllocationTable — the portfolio's holdings (P6.5, design §4.4).
 *
 * One row per holding: ticker, weight, sector, and fractional risk
 * contribution. Sorted by weight descending. Risk contributions are
 * labeled percentages (never color-only); a negative contribution is
 * labeled "reduces risk" since it diversifies the portfolio.
 */
import { HELP } from "../../content/help";
import { HowToRead } from "../charts/HowToRead";
import { formatWeight } from "../../lib/portfolioWizard";
import type { PortfolioHolding } from "../../api/portfolio";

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

/** The allocation table. */
export function AllocationTable({ holdings, onOpenCompany }: AllocationTableProps) {
  const sorted = [...holdings].sort((a, b) => b.weight - a.weight);
  return (
    <section
      aria-label="Portfolio allocation"
      className="rounded-large border-1 border-default-200 bg-content1 p-4 shadow-small"
    >
      <header className="mb-2 flex items-center justify-between gap-2">
        <h3 className="text-medium font-medium">Allocation</h3>
        <HowToRead text={HELP.allocationTable} />
      </header>
      <table data-testid="allocation-table" className="w-full text-small">
        <thead>
          <tr className="border-b-1 border-default-200 text-left text-default-500">
            <th scope="col" className="py-1 pr-2">Ticker</th>
            <th scope="col" className="py-1 pr-2">Weight</th>
            <th scope="col" className="py-1 pr-2">Sector</th>
            <th scope="col" className="py-1">Share of risk</th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((holding) => (
            <tr
              key={holding.ticker}
              className="border-b-1 border-default-100 last:border-b-0"
            >
              <td className="py-1 pr-2">
                {onOpenCompany ? (
                  <button
                    type="button"
                    onClick={() => onOpenCompany(holding.ticker)}
                    className="font-medium text-primary-700 underline-offset-2 hover:underline"
                  >
                    {holding.ticker}
                  </button>
                ) : (
                  <span className="font-medium">{holding.ticker}</span>
                )}
              </td>
              <td className="py-1 pr-2 tabular-nums">{formatWeight(holding.weight)}</td>
              <td className="py-1 pr-2">{holding.sector ?? "N/A"}</td>
              <td className="py-1 tabular-nums">{riskLabel(holding.risk_contribution)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
