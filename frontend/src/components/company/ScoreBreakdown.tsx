/**
 * ScoreBreakdown — six pillars with raw inputs (P5.4, §4.3 §4).
 *
 * Each pillar row shows the normalized score, its composite weight, and
 * expands to the raw inputs behind it (§4.3.3: nothing hidden). Missing
 * pillars show N/A with the API's reason.
 */
import { ChartColumn, ChevronDown } from "@gravity-ui/icons";
import { Button, Chip, Skeleton } from "@heroui/react";
import { useState } from "react";
import type { PillarBreakdown as PillarBreakdownRow } from "../../api/company";
import { HELP } from "../../content/help";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import { useScoreBreakdown } from "../../hooks/useCompany";
import { PILLAR_LABELS, type PillarKey } from "../../api/types";
import { GRADE_COLOR } from "../charts/chartTheme";
import { EmptyState } from "../ui/EmptyState";
import { ScoreRing } from "../ui/ScoreRing";
import { SectionCard } from "../ui/SectionCard";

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
    return Math.abs(value) >= 1000
      ? value.toLocaleString("en-US")
      : String(value);
  }
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (Array.isArray(value)) return `${value.length} entries`;
  if (typeof value === "object") return "see below";
  return String(value);
}

function barColor(value: number): string {
  if (value >= 75) return "var(--success)";
  if (value >= 50) return "var(--accent)";
  if (value >= 30) return "var(--warning)";
  return "var(--danger)";
}

function PillarRow({ row }: { row: PillarBreakdownRow }) {
  const [open, setOpen] = useState(false);
  const label = PILLAR_LABELS[row.pillar as PillarKey] ?? row.pillar;
  const hasInputs = row.inputs !== null && Object.keys(row.inputs).length > 0;

  return (
    <li className="border-separator border-b py-3 last:border-b-0">
      <div className="flex items-center gap-3">
        <div className="flex w-32 shrink-0 items-center gap-1">
          {hasInputs ? (
            <Button
              isIconOnly
              size="sm"
              variant="ghost"
              aria-label={`expand ${label} inputs`}
              aria-expanded={open}
              onPress={() => setOpen((value) => !value)}
              className="size-6 min-w-6"
            >
              <ChevronDown
                className={`size-3.5 transition-transform ${open ? "rotate-180" : "-rotate-90"}`}
              />
            </Button>
          ) : (
            <span className="w-6" />
          )}
          <span className="text-sm font-medium">{label}</span>
        </div>
        <div
          className="bg-surface-tertiary h-2.5 flex-1 overflow-hidden rounded-full"
          aria-hidden="true"
        >
          {row.normalized !== null && (
            <div
              className="h-full rounded-full transition-[width] duration-700"
              style={{
                width: `${row.normalized}%`,
                background: barColor(row.normalized),
              }}
            />
          )}
        </div>
        <div className="flex shrink-0 items-center gap-2 text-sm">
          {row.weight !== null && (
            <span className="text-muted num hidden text-xs sm:inline">
              weight {(row.weight * 100).toFixed(0)}%
            </span>
          )}
          <span className="num w-10 text-right font-semibold">
            {row.normalized === null ? "N/A" : row.normalized.toFixed(0)}
          </span>
        </div>
      </div>
      {row.normalized === null && row.reason && (
        <p className="text-muted mt-1 pl-7 text-xs">{row.reason}</p>
      )}
      {open && hasInputs && (
        <dl
          data-testid={`pillar-inputs-${row.pillar}`}
          className="bg-surface-secondary/60 mt-3 ml-7 grid grid-cols-2 gap-x-6 gap-y-1.5 rounded-xl p-3 text-xs sm:grid-cols-3"
        >
          {Object.entries(row.inputs as Record<string, unknown>).map(
            ([key, value]) => (
              <div key={key} className="flex justify-between gap-2">
                <dt className="text-muted">{inputLabel(key)}</dt>
                <dd className="num font-medium">{renderInputValue(value)}</dd>
              </div>
            ),
          )}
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
    <section aria-label="Score breakdown" className="h-full">
      <SectionCard
        title="Score breakdown"
        as="h3"
        icon={<ChartColumn className="size-4.5" />}
        help={HELP.scoreBreakdown}
        className="h-full"
      >
        {query.isLoading ? (
          <Skeleton className="h-48 w-full rounded-2xl" />
        ) : !data ? (
          <EmptyState height={160}>No scoring run available yet.</EmptyState>
        ) : (
          <div className="flex flex-col gap-5 md:flex-row md:items-start">
            {data.composite && (
              <div className="bg-surface-secondary/60 flex shrink-0 flex-col items-center gap-2 rounded-2xl p-4 md:w-44">
                <ScoreRing
                  value={data.composite.score}
                  size={104}
                  color={GRADE_COLOR[data.composite.grade] ?? "var(--accent)"}
                >
                  <div className="text-center">
                    <div className="num text-2xl font-semibold leading-none">
                      {data.composite.score.toFixed(1)}
                    </div>
                    <div className="text-muted mt-1 text-[10px] uppercase">
                      of 100
                    </div>
                  </div>
                </ScoreRing>
                <p className="text-muted text-center text-xs">
                  Composite · grade{" "}
                  <strong className="text-foreground">
                    {data.composite.grade}
                  </strong>{" "}
                  · rank {data.composite.rank}
                </p>
                <Chip size="sm" variant="soft">
                  <code className="text-[10px]">
                    run {data.composite.run_id}
                  </code>
                </Chip>
              </div>
            )}
            <ul className="min-w-0 flex-1">
              {data.pillars.map((row) => (
                <PillarRow key={row.pillar} row={row} />
              ))}
            </ul>
          </div>
        )}
      </SectionCard>
    </section>
  );
}
