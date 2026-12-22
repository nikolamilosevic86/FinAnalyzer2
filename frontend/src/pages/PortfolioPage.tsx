/**
 * PortfolioPage — the Portfolio Builder (P6.5, design §4.4, J5).
 *
 * Wizard form (validated client-side against the backend's ranges) →
 * optimize → allocation table, frontier, correlation heatmap, metrics,
 * and the rule-based "Why this portfolio" explanation. The not-advice
 * caveat is always visible. Saved portfolios list below.
 */
import {
  ArrowDownToLine,
  ArrowUp,
  Briefcase,
  Bulb,
  Layers,
  Pulse,
  Rocket,
  Sliders,
  Thunderbolt,
} from "@gravity-ui/icons";
import { Button, Skeleton } from "@heroui/react";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { EmptyState } from "../components/ui/EmptyState";
import { PageHeader } from "../components/ui/PageHeader";
import { SectionCard } from "../components/ui/SectionCard";
import { StatTile } from "../components/ui/StatTile";
import { PanelErrorCard } from "../components/errors/PanelErrorCard";
import { AllocationTable } from "../components/portfolio/AllocationTable";
import { CorrelationHeatmap } from "../components/portfolio/CorrelationHeatmap";
import { FrontierChart } from "../components/portfolio/FrontierChart";
import { HELP } from "../content/help";
import { HowToRead } from "../components/charts/HowToRead";
import { useOptimizePortfolio, usePortfolioList } from "../hooks/usePortfolio";
import { loadCandidates } from "../lib/candidates";
import {
  allocationCsv,
  defaultParams,
  formatWeight,
  toRequest,
  UNIVERSES,
  validateParams,
  WIZARD_RANGES,
  type WizardParams,
} from "../lib/portfolioWizard";

/** One labeled numeric wizard field (native input styled as a HeroUI field). */
function NumberField({
  id,
  label,
  value,
  onChange,
  error,
  help,
  step = "0.01",
  suffix,
}: {
  id: string;
  label: string;
  value: number;
  onChange: (value: number) => void;
  error?: string | undefined;
  help: string;
  step?: string;
  suffix?: string;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      <div className="relative">
        <input
          id={id}
          type="number"
          step={step}
          value={Number.isFinite(value) ? value : ""}
          onChange={(event) => {
            // An emptied field must stay empty (NaN), not silently become 0.
            onChange(
              event.target.value === ""
                ? Number.NaN
                : Number(event.target.value),
            );
          }}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-error` : `${id}-help`}
          className={`input num w-full ${suffix ? "pr-12" : ""} ${error ? "!border-danger" : ""}`}
        />
        {suffix && (
          <span className="text-muted pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-xs">
            {suffix}
          </span>
        )}
      </div>
      {error ? (
        <p id={`${id}-error`} role="alert" className="text-danger text-xs">
          {error}
        </p>
      ) : (
        <p id={`${id}-help`} className="text-muted text-xs">
          {help}
        </p>
      )}
    </div>
  );
}

/** The Portfolio Builder page. */
export function PortfolioPage() {
  const queryClient = useQueryClient();
  const [params, setParams] = useState<WizardParams>(defaultParams);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [result, setResult] = useState<OptimizeResultState | null>(null);
  const [candidates] = useState<string[]>(() => loadCandidates());
  const optimize = useOptimizePortfolio();
  const savedList = usePortfolioList();

  const update = (patch: Partial<WizardParams>): void => {
    setParams((previous) => ({ ...previous, ...patch }));
  };

  const runOptimize = (): void => {
    const validation = validateParams(params);
    setErrors(validation);
    if (Object.keys(validation).length > 0) return;
    optimize.mutate(toRequest(params), {
      onSuccess: (response) => {
        setResult(response);
        // The POST persists server-side — refresh the saved list, which is
        // otherwise stale for up to staleTime (60 s).
        void queryClient.invalidateQueries({ queryKey: ["portfolio-list"] });
      },
    });
  };

  const exportCsv = (): void => {
    if (!result) return;
    const blob = new Blob([allocationCsv(result.holdings)], {
      type: "text/csv",
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${result.portfolio_id}.csv`;
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  };

  const blockedDetail =
    optimize.error !== null && optimize.error !== undefined
      ? ((optimize.error as { message?: string }).message ??
        "The optimizer could not run.")
      : null;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        eyebrow="Optimizer"
        title="Portfolio Builder"
        description="Mean-variance optimization over the scored universe with per-name, sector and liquidity constraints. Every result explains itself."
        actions={
          result ? (
            <Button size="sm" variant="secondary" onPress={exportCsv}>
              <ArrowDownToLine className="size-4" />
              Export CSV
            </Button>
          ) : undefined
        }
      />

      <section aria-label="Portfolio parameters">
        <SectionCard
          title="Parameters"
          as="h3"
          icon={<Sliders className="size-4.5" />}
          help={HELP.portfolioWizard}
          description="Validated against the optimizer's limits before anything is sent."
        >
          <form
            onSubmit={(event) => {
              event.preventDefault();
              runOptimize();
            }}
          >
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <NumberField
                id="n-assets"
                label="Number of names"
                value={params.nAssets}
                onChange={(value) => update({ nAssets: value })}
                error={errors.nAssets}
                help={`${WIZARD_RANGES.nAssets.min}–${WIZARD_RANGES.nAssets.max}`}
                step="1"
                suffix="names"
              />
              <NumberField
                id="max-weight"
                label="Per-name cap"
                value={params.maxWeight}
                onChange={(value) => update({ maxWeight: value })}
                error={errors.maxWeight}
                help={`${WIZARD_RANGES.maxWeight.min * 100}%–${WIZARD_RANGES.maxWeight.max * 100}% (as a fraction)`}
              />
              <NumberField
                id="sector-cap"
                label="Sector cap"
                value={params.sectorCap}
                onChange={(value) => update({ sectorCap: value })}
                error={errors.sectorCap}
                help={`up to ${WIZARD_RANGES.sectorCap.max * 100}% per sector`}
              />
              <NumberField
                id="gamma"
                label="Risk aversion"
                value={params.gamma}
                onChange={(value) => update({ gamma: value })}
                error={errors.gamma}
                help="higher = more conservative"
                suffix="γ"
              />
              <div className="flex flex-col gap-1.5">
                <label htmlFor="universe" className="text-sm font-medium">
                  Universe
                </label>
                <select
                  id="universe"
                  value={params.universe}
                  onChange={(event) =>
                    update({
                      universe: event.target.value as WizardParams["universe"],
                    })
                  }
                  className="input w-full cursor-pointer"
                >
                  {UNIVERSES.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
                <p className="text-muted text-xs">
                  the scored pool to draw from
                </p>
              </div>
              <NumberField
                id="min-adv"
                label="Liquidity floor (USD ADV)"
                value={params.minAdvUsd}
                onChange={(value) => update({ minAdvUsd: value })}
                error={errors.minAdvUsd}
                help="median daily traded value"
                step="10000"
                suffix="USD"
              />
            </div>
            <div className="border-separator mt-5 flex flex-wrap items-center justify-between gap-3 border-t pt-4">
              {candidates.length > 0 ? (
                <p className="text-muted max-w-2xl text-xs">
                  Portfolio candidates from company pages:{" "}
                  {candidates.join(", ")} — the optimizer draws from the full
                  scored pool; candidates are a starting point for research.
                </p>
              ) : (
                <span />
              )}
              <Button
                type="submit"
                variant="primary"
                isPending={optimize.isPending}
                onPress={runOptimize}
                className="min-w-36"
              >
                <Rocket className="size-4" />
                Optimize
              </Button>
            </div>
          </form>
        </SectionCard>
      </section>

      {blockedDetail && (
        <PanelErrorCard
          message={blockedDetail}
          correlationId="portfolio-optimize"
          onRetry={runOptimize}
        />
      )}

      {optimize.isPending && (
        <div role="status" className="flex flex-col gap-4">
          <span className="sr-only">Optimizing…</span>
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-24 rounded-2xl" />
            ))}
          </div>
          <Skeleton className="h-72 rounded-2xl" />
        </div>
      )}

      {result && (
        <>
          <section
            aria-label="Portfolio metrics"
            className="flex flex-col gap-3"
          >
            <div className="flex items-center gap-2">
              <h3 className="text-base font-semibold tracking-tight">
                Metrics
              </h3>
              <HowToRead text={HELP.portfolioMetrics} />
            </div>
            <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
              <StatTile
                label="Expected return"
                value={formatWeight(result.metrics.exp_return ?? 0)}
                icon={<ArrowUp className="size-4" />}
                tone="success"
                hint="annualized, model estimate"
              />
              <StatTile
                label="Expected volatility"
                value={formatWeight(result.metrics.exp_vol ?? 0)}
                icon={<Pulse className="size-4" />}
                tone="warning"
                hint="annualized std. dev."
              />
              <StatTile
                label="Sharpe ratio"
                value={(result.metrics.sharpe ?? 0).toFixed(2)}
                icon={<Thunderbolt className="size-4" />}
                hint="return per unit of risk"
              />
              <StatTile
                label="Effective positions"
                value={(result.metrics.effective_n ?? 0).toFixed(1)}
                icon={<Layers className="size-4" />}
                tone="default"
                hint={`${result.holdings.length} holdings`}
              />
            </div>
          </section>

          <AllocationTable holdings={result.holdings} />

          <section aria-label="Why this portfolio">
            <SectionCard
              title="Why this portfolio"
              as="h3"
              icon={<Bulb className="size-4.5" />}
              help={HELP.allocationTable}
            >
              <p className="text-sm leading-relaxed">{result.explanation}</p>
              {result.binding_constraints &&
                result.binding_constraints.length > 0 && (
                  <div className="mt-3">
                    <p className="text-muted mb-1.5 text-xs font-medium tracking-wide uppercase">
                      Binding constraints
                    </p>
                    <ul className="flex flex-wrap gap-2 text-sm">
                      {result.binding_constraints.map((constraint) => (
                        <li
                          key={constraint}
                          className="bg-warning-soft text-warning-soft-foreground rounded-lg px-2.5 py-1 font-mono text-xs"
                        >
                          {constraint}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              {result.dropped.length > 0 && (
                <p className="text-muted mt-3 text-sm">
                  Dropped below the minimum weight: {result.dropped.join(", ")}.
                </p>
              )}
              <p className="text-muted mt-3 text-xs">
                Model estimates, not advice.
              </p>
            </SectionCard>
          </section>

          <div className="grid gap-6 xl:grid-cols-2">
            {result.frontier && result.frontier.length > 0 && (
              <FrontierChart points={result.frontier} />
            )}
            {result.correlation && (
              <CorrelationHeatmap correlation={result.correlation} />
            )}
          </div>
        </>
      )}

      <section aria-label="Saved portfolios">
        <SectionCard
          title="Saved portfolios"
          as="h3"
          icon={<Briefcase className="size-4.5" />}
        >
          {savedList.isLoading && (
            <div role="status" className="flex flex-col gap-2">
              <span className="sr-only">Loading…</span>
              <Skeleton className="h-10 rounded-xl" />
              <Skeleton className="h-10 rounded-xl" />
            </div>
          )}
          {savedList.data && savedList.data.portfolios.length === 0 && (
            <EmptyState height={120} icon={<Briefcase className="size-5" />}>
              No saved portfolios yet — run the optimizer above to create one.
            </EmptyState>
          )}
          {savedList.data && savedList.data.portfolios.length > 0 && (
            <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {savedList.data.portfolios.map((portfolio) => (
                <li
                  key={portfolio.portfolio_id}
                  className="bg-surface-secondary/60 flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm"
                >
                  <span className="bg-accent-soft text-accent-soft-foreground grid size-8 shrink-0 place-items-center rounded-lg">
                    <Briefcase className="size-4" />
                  </span>
                  <span className="min-w-0">
                    <span className="block truncate font-mono text-xs font-semibold">
                      {portfolio.portfolio_id}
                    </span>
                    <span className="text-muted block text-xs">
                      {portfolio.universe} · {portfolio.n_holdings} holdings ·{" "}
                      {new Date(portfolio.created_at).toLocaleDateString()}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </SectionCard>
      </section>
    </div>
  );
}

/** Local alias so the page compiles without importing the API type twice. */
type OptimizeResultState = {
  portfolio_id: string;
  metrics: Record<string, number>;
  holdings: {
    ticker: string;
    weight: number;
    sector: string | null;
    risk_contribution: number;
  }[];
  frontier:
    | {
        kind: "min_vol" | "max_sharpe" | "user";
        exp_return: number;
        exp_vol: number;
        sharpe: number;
        weights: Record<string, number>;
      }[]
    | null;
  correlation: {
    tickers: string[];
    matrix: number[][];
  } | null;
  explanation: string;
  binding_constraints: string[] | null;
  dropped: string[];
};
