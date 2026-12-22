/**
 * RankingTable (P2.12, design §4.2): the ranked dashboard table.
 *
 * Sorted by score desc by default, sortable headers, ▲/▼ rank-change
 * arrows with numbers (never color-only), expandable rows showing the six
 * pillar mini-bars, N/A-with-reason for missing values.
 */
import { Fragment, useMemo, useState } from "react";
import { PILLAR_KEYS, PILLAR_LABELS, type RankingRow } from "../../api/types";
import { ConfidenceBadge } from "./ConfidenceBadge";
import { RiskBandChip } from "./RiskBandChip";
import { ScoreBadge } from "./ScoreBadge";

interface RankingTableProps {
  rows: RankingRow[];
  /** Called when the user opens a company page from a row (optional). */
  onOpenCompany?: (ticker: string) => void;
}

type SortKey = "score" | "ticker" | "name";

/** Format a dividend yield as a percentage; null → N/A (never 0). */
function formatYield(value: number | null | undefined): string {
  if (value === null || value === undefined) {
    return "N/A";
  }
  return `${(value * 100).toFixed(1)}%`;
}

export function RankingTable({ rows, onOpenCompany }: RankingTableProps) {
  const [sortKey, setSortKey] = useState<SortKey>("score");
  const [expanded, setExpanded] = useState<string | null>(null);

  const sorted = useMemo(() => {
    const copy = [...rows];
    copy.sort((a, b) => {
      if (sortKey === "score") {
        return b.score - a.score;
      }
      return String(a[sortKey]).localeCompare(String(b[sortKey]));
    });
    return copy;
  }, [rows, sortKey]);

  const toggleSort = (key: SortKey) => {
    setSortKey(key);
  };

  return (
    <table className="w-full border-collapse text-small">
      <thead>
        <tr className="border-b-1 border-default-200 text-left text-default-600">
          <th scope="col" className="p-2">
            <button type="button" onClick={() => toggleSort("ticker")}>
              Ticker
            </button>
          </th>
          <th scope="col" className="p-2">
            <button type="button" onClick={() => toggleSort("name")}>
              Name
            </button>
          </th>
          <th scope="col" className="p-2">
            <button type="button" onClick={() => toggleSort("score")}>
              Score
            </button>
          </th>
          <th scope="col" className="p-2">Confidence</th>
          <th scope="col" className="p-2">Risk</th>
          <th scope="col" className="p-2">Div yield</th>
          <th scope="col" className="p-2">Δ Rank</th>
          <th scope="col" className="p-2" aria-label="Expand row" />
        </tr>
      </thead>
      <tbody>
        {sorted.map((row) => (
          <Fragment key={row.ticker}>
            <tr
              className="border-b-1 border-default-100 hover:bg-default-50"
            >
              <td data-testid="ranking-ticker" className="p-2 font-medium">
                {onOpenCompany ? (
                  <button
                    type="button"
                    onClick={() => onOpenCompany(row.ticker)}
                    className="hover:underline"
                    aria-label={`open ${row.ticker} company page`}
                  >
                    {row.ticker}
                  </button>
                ) : (
                  row.ticker
                )}
              </td>
              <td className="p-2">{row.name}</td>
              <td className="p-2">
                <ScoreBadge score={row.score} grade={row.grade} />
              </td>
              <td className="p-2">
                <ConfidenceBadge pillars={row.pillars} />
              </td>
              <td className="p-2">
                <RiskBandChip
                  band={row.riskBand ?? "Moderate"}
                  annualizedVol={row.annualizedVol ?? null}
                />
              </td>
              <td className="p-2 tabular-nums">{formatYield(row.dividendYield)}</td>
              <td className="p-2 tabular-nums">
                {row.rankChange === null || row.rankChange === undefined
                  ? "—"
                  : row.rankChange > 0
                    ? `▲ ${row.rankChange}`
                    : row.rankChange < 0
                      ? `▼ ${Math.abs(row.rankChange)}`
                      : "—"}
              </td>
              <td className="p-2">
                <button
                  type="button"
                  aria-label={`expand ${row.ticker}`}
                  aria-expanded={expanded === row.ticker}
                  onClick={() =>
                    setExpanded((current) =>
                      current === row.ticker ? null : row.ticker,
                    )
                  }
                  className="rounded-small px-2 py-0.5 hover:bg-default-100"
                >
                  {expanded === row.ticker ? "▾" : "▸"}
                </button>
              </td>
            </tr>
            {expanded === row.ticker && (
              <tr>
                <td colSpan={8} className="bg-default-50 p-3">
                  <div
                    data-testid={`pillar-breakdown-${row.ticker}`}
                    className="flex flex-wrap gap-4"
                  >
                    {PILLAR_KEYS.map((pillar) => (
                      <div key={pillar} className="min-w-24">
                        <div className="mb-1 flex justify-between text-tiny text-default-600">
                          <span>{PILLAR_LABELS[pillar]}</span>
                          <span className="tabular-nums">
                            {row.pillars[pillar] !== undefined
                              ? row.pillars[pillar].toFixed(0)
                              : "N/A"}
                          </span>
                        </div>
                        <div className="h-1.5 w-full rounded-full bg-default-200">
                          <div
                            className="h-1.5 rounded-full bg-primary-500"
                            style={{ width: `${row.pillars[pillar] ?? 0}%` }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                </td>
              </tr>
            )}
          </Fragment>
        ))}
      </tbody>
    </table>
  );
}
