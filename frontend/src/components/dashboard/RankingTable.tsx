/**
 * RankingTable (P2.12, design §4.2): the ranked dashboard table.
 *
 * Sorted by score desc by default (unscored rows always last), sortable headers, ▲/▼ rank-change
 * arrows with numbers (never color-only), expandable rows showing the six
 * pillar mini-bars, N/A-with-reason for missing values.
 */
import {
  ArrowDown,
  ArrowUp,
  ChevronDown,
  ChevronsExpandVertical,
} from "@gravity-ui/icons";
import { Button } from "@heroui/react";
import { Fragment, useMemo, useState, type MouseEvent } from "react";
import {
  PILLAR_KEYS,
  PILLAR_LABELS,
  isScoredRow,
  type RankingRow,
} from "../../api/types";
import {
  formatCurrency,
  formatDeltaPercent,
  formatIsoDate,
} from "../../lib/format";
import { ConfidenceBadge } from "./ConfidenceBadge";
import { RiskBandChip } from "./RiskBandChip";
import { ScoreBadge } from "./ScoreBadge";
import { GRADE_COLOR } from "../charts/chartTheme";

interface RankingTableProps {
  rows: RankingRow[];
  /** Called when the user opens a company page from a row (optional). */
  onOpenCompany?: (ticker: string) => void;
}

type SortKey = "score" | "ticker" | "name";

/**
 * True when a click started on an interactive control inside the row
 * (ticker/name buttons, the expand chevron) — those handle themselves, so
 * the row-level "open company" handler must not fire a second time.
 */
function isFromInteractiveControl(event: MouseEvent<HTMLElement>): boolean {
  const target = event.target;
  return (
    target instanceof Element &&
    target.closest("button, a, input, [role='button']") !== null
  );
}
type SortDir = "asc" | "desc";

/** Format a dividend yield as a percentage; null → N/A (never 0). */
function formatYield(value: number | null | undefined): string {
  if (value === null || value === undefined) {
    return "N/A";
  }
  return `${(value * 100).toFixed(1)}%`;
}

/** Tooltip text naming the day a price refers to (N/A-safe). */
function priceDateTitle(priceDate: string | null | undefined): string {
  return priceDate
    ? `Price as of ${formatIsoDate(priceDate, { dateStyle: "medium" })}`
    : "Price date not available";
}

/** Latest close in the row's reporting currency; null → N/A (never 0). */
function PriceCell({ row }: { row: RankingRow }) {
  if (row.price === null || row.price === undefined) {
    return (
      <span className="text-muted" title="No price downloaded yet">
        N/A
      </span>
    );
  }
  return (
    <span title={priceDateTitle(row.priceDate)}>
      {formatCurrency(row.price, row.currency)}
    </span>
  );
}

/** 1-day change as ▲/▼ plus a signed one-decimal percent; null → N/A. */
function ChangeCell({ row }: { row: RankingRow }) {
  const change = row.change1d;
  if (change === null || change === undefined) {
    return (
      <span className="text-muted" title="1-day change not available">
        N/A
      </span>
    );
  }
  const arrow = change > 0 ? "▲" : change < 0 ? "▼" : "●";
  const tone =
    change > 0 ? "text-success" : change < 0 ? "text-danger" : "text-muted";
  return (
    <span
      className={`font-medium ${tone}`}
      title={`1-day change · ${priceDateTitle(row.priceDate)}`}
    >
      {arrow} {formatDeltaPercent(change)}
    </span>
  );
}

/** Deterministic hue per ticker for the avatar tile. */
function tickerHue(ticker: string): number {
  let hash = 0;
  for (const ch of ticker) hash = (hash * 31 + ch.charCodeAt(0)) % 360;
  return hash;
}

export function TickerAvatar({
  ticker,
  size = "md",
}: {
  ticker: string;
  size?: "md" | "lg";
}) {
  const hue = tickerHue(ticker);
  return (
    <span
      aria-hidden="true"
      className={`grid shrink-0 place-items-center font-bold text-white shadow-sm ${
        size === "lg"
          ? "size-14 rounded-2xl text-lg"
          : "size-9 rounded-xl text-[11px]"
      }`}
      style={{
        background: `linear-gradient(135deg, oklch(0.62 0.17 ${hue}), oklch(0.52 0.19 ${(hue + 40) % 360}))`,
      }}
    >
      {ticker.replace(/[^A-Z0-9]/gi, "").slice(0, size === "lg" ? 3 : 2)}
    </span>
  );
}

function SortHeader({
  label,
  column,
  sortKey,
  sortDir,
  onSort,
  align = "left",
}: {
  label: string;
  column: SortKey;
  sortKey: SortKey;
  sortDir: SortDir;
  onSort: (key: SortKey) => void;
  align?: "left" | "right";
}) {
  const active = sortKey === column;
  return (
    <button
      type="button"
      onClick={() => onSort(column)}
      className={`hover:text-foreground inline-flex items-center gap-1 uppercase transition-colors ${
        active ? "text-foreground" : ""
      } ${align === "right" ? "flex-row-reverse" : ""}`}
    >
      {label}
      {active ? (
        sortDir === "asc" ? (
          <ArrowUp className="size-3" aria-hidden="true" />
        ) : (
          <ArrowDown className="size-3" aria-hidden="true" />
        )
      ) : (
        <ChevronsExpandVertical
          className="size-3 opacity-40"
          aria-hidden="true"
        />
      )}
    </button>
  );
}

export function RankingTable({ rows, onOpenCompany }: RankingTableProps) {
  const [sortKey, setSortKey] = useState<SortKey>("score");
  const [sortDir, setSortDir] = useState<SortDir>("desc");
  const [expanded, setExpanded] = useState<string | null>(null);

  const sorted = useMemo(() => {
    const copy = [...rows];
    copy.sort((a, b) => {
      if (sortKey === "score") {
        // Unscored rows always come last, in either direction.
        if (a.score === null || b.score === null) {
          if (a.score === b.score) return a.ticker.localeCompare(b.ticker);
          return a.score === null ? 1 : -1;
        }
        const diff = a.score - b.score;
        return sortDir === "asc" ? diff : -diff;
      }
      const cmp = String(a[sortKey]).localeCompare(String(b[sortKey]));
      return sortDir === "asc" ? cmp : -cmp;
    });
    return copy;
  }, [rows, sortKey, sortDir]);

  const toggleSort = (key: SortKey) => {
    if (key === sortKey) {
      setSortDir((dir) => (dir === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir(key === "score" ? "desc" : "asc");
    }
  };

  return (
    <div className="-mx-2 overflow-x-auto px-2">
      <table className="fa-table min-w-[980px]">
        <thead>
          <tr>
            <th scope="col" className="w-14">
              #
            </th>
            <th scope="col">
              <SortHeader
                label="Ticker"
                column="ticker"
                sortKey={sortKey}
                sortDir={sortDir}
                onSort={toggleSort}
              />
            </th>
            <th scope="col">
              <SortHeader
                label="Name"
                column="name"
                sortKey={sortKey}
                sortDir={sortDir}
                onSort={toggleSort}
              />
            </th>
            <th scope="col" className="text-right">
              Price
            </th>
            <th scope="col" className="text-right">
              1D
            </th>
            <th scope="col">
              <SortHeader
                label="Score"
                column="score"
                sortKey={sortKey}
                sortDir={sortDir}
                onSort={toggleSort}
              />
            </th>
            <th scope="col">Confidence</th>
            <th scope="col">Risk</th>
            <th scope="col" className="text-right">
              Div yield
            </th>
            <th scope="col">Δ Rank</th>
            <th scope="col" aria-label="Expand row" className="w-12" />
          </tr>
        </thead>
        <tbody>
          {sorted.map((row) => {
            const isOpen = expanded === row.ticker;
            return (
              <Fragment key={row.ticker}>
                <tr
                  onClick={
                    onOpenCompany
                      ? (event) => {
                          if (!isFromInteractiveControl(event)) {
                            onOpenCompany(row.ticker);
                          }
                        }
                      : undefined
                  }
                  className={`fa-row-hover transition-colors ${onOpenCompany ? "cursor-pointer" : ""} ${isOpen ? "[&>td]:bg-surface-secondary/60" : ""}`}
                >
                  <td className="text-muted num text-xs font-medium">
                    {row.rank ?? "—"}
                  </td>
                  <td>
                    <div className="flex items-center gap-3">
                      <TickerAvatar ticker={row.ticker} />
                      <span
                        data-testid="ranking-ticker"
                        className="font-semibold tracking-tight"
                      >
                        {onOpenCompany ? (
                          <button
                            type="button"
                            onClick={() => onOpenCompany(row.ticker)}
                            className="hover:text-accent rounded-md outline-none transition-colors focus-visible:ring-2 focus-visible:ring-[var(--focus)]"
                            aria-label={`open ${row.ticker} company page`}
                          >
                            {row.ticker}
                          </button>
                        ) : (
                          row.ticker
                        )}
                      </span>
                    </div>
                  </td>
                  <td className="max-w-[16rem]">
                    <div className="truncate font-medium">
                      {onOpenCompany ? (
                        <button
                          type="button"
                          onClick={() => onOpenCompany(row.ticker)}
                          className="hover:text-accent max-w-full truncate rounded-md text-left outline-none transition-colors focus-visible:ring-2 focus-visible:ring-[var(--focus)]"
                          aria-label={`view ${row.name} details`}
                        >
                          {row.name}
                        </button>
                      ) : (
                        row.name
                      )}
                    </div>
                    {row.sector && (
                      <div className="text-muted truncate text-xs">
                        {row.sector}
                      </div>
                    )}
                  </td>
                  <td className="num text-right">
                    <PriceCell row={row} />
                  </td>
                  <td className="num text-right">
                    <ChangeCell row={row} />
                  </td>
                  <td>
                    <div className="flex items-center gap-3">
                      <ScoreBadge score={row.score} grade={row.grade} />
                      {isScoredRow(row) && (
                        <span
                          className="bg-surface-tertiary hidden h-1.5 w-16 overflow-hidden rounded-full lg:block"
                          aria-hidden="true"
                        >
                          <span
                            className="block h-full rounded-full"
                            style={{
                              width: `${Math.max(0, Math.min(100, row.score))}%`,
                              background:
                                GRADE_COLOR[row.grade] ?? "var(--accent)",
                            }}
                          />
                        </span>
                      )}
                    </div>
                  </td>
                  <td>
                    {isScoredRow(row) ? (
                      <ConfidenceBadge pillars={row.pillars} />
                    ) : (
                      <span className="text-muted text-xs">N/A</span>
                    )}
                  </td>
                  <td>
                    <RiskBandChip
                      band={row.riskBand}
                      annualizedVol={row.annualizedVol ?? null}
                    />
                  </td>
                  <td className="num text-right">
                    {formatYield(row.dividendYield)}
                  </td>
                  <td className="num">
                    {row.rankChange === null ||
                    row.rankChange === undefined ||
                    row.rankChange === 0 ? (
                      <span className="text-muted">—</span>
                    ) : row.rankChange > 0 ? (
                      <span className="bg-success-soft text-success-soft-foreground rounded-full px-2 py-0.5 text-xs font-semibold">
                        ▲ {row.rankChange}
                      </span>
                    ) : (
                      <span className="bg-danger-soft text-danger-soft-foreground rounded-full px-2 py-0.5 text-xs font-semibold">
                        ▼ {Math.abs(row.rankChange)}
                      </span>
                    )}
                  </td>
                  <td onClick={(event) => event.stopPropagation()}>
                    <Button
                      isIconOnly
                      size="sm"
                      variant="ghost"
                      aria-label={`expand ${row.ticker}`}
                      aria-expanded={isOpen}
                      onPress={() =>
                        setExpanded((current) =>
                          current === row.ticker ? null : row.ticker,
                        )
                      }
                    >
                      <ChevronDown
                        className={`size-4 transition-transform ${isOpen ? "rotate-180" : ""}`}
                      />
                    </Button>
                  </td>
                </tr>
                {isOpen && (
                  <tr>
                    <td colSpan={11} className="bg-surface-secondary/40">
                      <div
                        data-testid={`pillar-breakdown-${row.ticker}`}
                        className="grid grid-cols-2 gap-x-6 gap-y-3 py-1 sm:grid-cols-3 lg:grid-cols-6"
                      >
                        {PILLAR_KEYS.map((pillar) => {
                          const value = row.pillars[pillar];
                          return (
                            <div key={pillar}>
                              <div className="mb-1.5 flex justify-between text-xs">
                                <span className="text-muted font-medium">
                                  {PILLAR_LABELS[pillar]}
                                </span>
                                <span className="num font-semibold">
                                  {value !== undefined
                                    ? value.toFixed(0)
                                    : "N/A"}
                                </span>
                              </div>
                              <div className="bg-surface-tertiary h-2 w-full overflow-hidden rounded-full">
                                <div
                                  className="from-accent to-success h-2 rounded-full bg-gradient-to-r transition-[width] duration-500"
                                  style={{ width: `${value ?? 0}%` }}
                                />
                              </div>
                            </div>
                          );
                        })}
                      </div>
                      {onOpenCompany && (
                        <div className="mt-4 flex justify-end">
                          <Button
                            size="sm"
                            variant="primary"
                            aria-label={`view full ${row.ticker} company page`}
                            onPress={() => onOpenCompany(row.ticker)}
                          >
                            View full company page →
                          </Button>
                        </div>
                      )}
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
