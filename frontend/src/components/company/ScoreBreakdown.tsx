/**
 * ScoreBreakdown — six pillars with raw inputs (P5.4, §4.3 §4).
 *
 * Each pillar row shows the normalized score, its composite weight, and
 * expands to the raw inputs behind it (§4.3.3: nothing hidden). Missing
 * pillars show N/A with the API's reason.
 */
import { useState } from "react";
import type { PillarBreakdown as PillarBreakdownRow } from "../../api/company";
import { HELP } from "../../content/help";
import { HowToRead } from "../charts/HowToRead";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import { useScoreBreakdown } from "../../hooks/useCompany";
import { PILLAR_LABELS, type PillarKey } from "../../api/types";

interface ScoreBreakdownProps {
  ticker: string;
}

/** Human-readable labels for the ML pillar's per-model input keys. */
function inputLabel(key: string): string {
  return key.replace(/_/g, " ");
}

/** Render one input value compactly. */
function renderInputValue(value: unknown): string {
  if (value === null || value === undefined) return "N/A";
  if (typeof value === "number") {
    return Math.abs(value) >= 1000 ? value.toLocaleString("en-US") : String(value);
  }
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (Array.isArray(value)) return `${value.length} entries`;
  if (typeof value === "object") return "see below";
  return String(value);
}

function PillarRow({ row }: { row: PillarBreakdownRow }) {
  const [open, setOpen] = useState(false);
  const label = PILLAR_LABELS[row.pillar as PillarKey] ?? row.pillar;
  const hasInputs = row.inputs !== null && Object.keys(row.inputs).length > 0;

  return (
    <li className="border-b-1 border-default-100 py-2 last:border-b-0">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          {hasInputs && (
            <button
              type="button"
              aria-label={`expand ${label} inputs`}
              aria-expanded={open}
              onClick={() => setOpen((value) => !value)}
              className="rounded-small px-1 hover:bg-default-100"
            >
              {open ? "▾" : "▸"}
            </button>
          )}
          <span className="text-small font-medium">{label}</span>
        </div>
        <div className="flex items-center gap-3 text-small tabular-nums">
          {row.weight !== null && (
            <span className="text-tiny text-default-500">
              weight {(row.weight * 100).toFixed(0)}%
            </span>
          )}
          <span className="w-12 text-right font-medium">
            {row.normalized === null ? "N/A" : row.normalized.toFixed(0)}
          </span>
        </div>
      </div>
      {row.normalized === null && row.reason && (
        <p className="mt-1 pl-6 text-tiny text-default-500">{row.reason}</p>
      )}
      {open && hasInputs && (
        <dl
          data-testid={`pillar-inputs-${row.pillar}`}
          className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 pl-6 text-tiny text-default-600 sm:grid-cols-3"
        >
          {Object.entries(row.inputs as Record<string, unknown>).map(([key, value]) => (
            <div key={key} className="flex justify-between gap-2">
              <dt className="text-default-500">{inputLabel(key)}</dt>
              <dd className="tabular-nums">{renderInputValue(value)}</dd>
            </div>
          ))}
        </dl>
      )}
    </li>
  );
}

export function ScoreBreakdown({ ticker }: ScoreBreakdownProps) {
  const query = useScoreBreakdown(ticker);

  if (query.isError) {
    return (
      <PanelErrorCard
        message="Could not load the score breakdown."
        correlationId=""
        onRetry={() => void query.refetch()}
      />
    );
  }

  const data = query.data;

  return (
    <section aria-label="Score breakdown" className="space-y-2">
      <header className="flex items-center gap-2">
        <h3 className="text-medium font-medium">Score breakdown</h3>
        <HowToRead text={HELP.scoreBreakdown} />
      </header>
      {query.isLoading ? (
        <div className="h-40 w-full rounded-medium bg-default-100 motion-safe:animate-pulse" />
      ) : !data ? (
        <p className="text-small text-default-500">No scoring run available yet.</p>
      ) : (
        <>
          {data.composite && (
            <p className="text-small text-default-600">
              Composite <strong className="tabular-nums">{data.composite.score.toFixed(1)}</strong>{" "}
              (grade {data.composite.grade}, rank {data.composite.rank}) · run{" "}
              <code className="text-tiny">{data.composite.run_id}</code>
            </p>
          )}
          <ul className="rounded-large border-1 border-default-200 bg-content1 px-4">
            {data.pillars.map((row) => (
              <PillarRow key={row.pillar} row={row} />
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
