/**
 * PortfolioPage — the Portfolio Builder (P6.5, design §4.4, J5).
 *
 * Wizard form (validated client-side against the backend's ranges) →
 * optimize → allocation table, frontier, correlation heatmap, metrics,
 * and the rule-based "Why this portfolio" explanation. The not-advice
 * caveat is always visible. Saved portfolios list below.
 */
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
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

/** One labeled numeric wizard field. */
function NumberField({
  id,
  label,
  value,
  onChange,
  error,
  help,
  step = "0.01",
}: {
  id: string;
  label: string;
  value: number;
  onChange: (value: number) => void;
  error?: string | undefined;
  help: string;
  step?: string;
}) {
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-small font-medium">
        {label}
      </label>
      <input
        id={id}
        type="number"
        step={step}
        value={Number.isFinite(value) ? value : ""}
        onChange={(event) => {
          // An emptied field must stay empty (NaN), not silently become 0.
          onChange(event.target.value === "" ? Number.NaN : Number(event.target.value));
        }}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-error` : `${id}-help`}
        className="rounded-small border-1 border-default-300 bg-content1 px-2 py-1 text-small focus:outline-focus"
      />
      {error ? (
        <p id={`${id}-error`} role="alert" className="text-tiny text-danger-600">
          {error}
        </p>
      ) : (
        <p id={`${id}-help`} className="text-tiny text-default-500">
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
    const blob = new Blob([allocationCsv(result.holdings)], { type: "text/csv" });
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
      ? (optimize.error as { message?: string }).message ?? "The optimizer could not run."
      : null;

  return (
    <div className="flex flex-col gap-4 p-4">
      <h2 className="text-large font-semibold">Portfolio Builder</h2>

      <section
        aria-label="Portfolio parameters"
        className="rounded-large border-1 border-default-200 bg-content1 p-4 shadow-small"
      >
        <header className="mb-3 flex items-center justify-between gap-2">
          <h3 className="text-medium font-medium">Parameters</h3>
          <HowToRead text={HELP.portfolioWizard} />
        </header>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <NumberField
            id="n-assets"
            label="Number of names"
            value={params.nAssets}
            onChange={(value) => update({ nAssets: value })}
            error={errors.nAssets}
            help={`${WIZARD_RANGES.nAssets.min}–${WIZARD_RANGES.nAssets.max}`}
            step="1"
          />
          <NumberField
            id="max-weight"
            label="Per-name cap"
            value={params.maxWeight}
            onChange={(value) => update({ maxWeight: value })}
            error={errors.maxWeight}
            help={`${WIZARD_RANGES.maxWeight.min * 100}%–${WIZARD_RANGES.maxWeight.max * 100}%`}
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
          />
          <div className="flex flex-col gap-1">
            <label htmlFor="universe" className="text-small font-medium">
              Universe
            </label>
            <select
              id="universe"
              value={params.universe}
              onChange={(event) => update({ universe: event.target.value as WizardParams["universe"] })}
              className="rounded-small border-1 border-default-300 bg-content1 px-2 py-1 text-small focus:outline-focus"
            >
              {UNIVERSES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>
          <NumberField
            id="min-adv"
            label="Liquidity floor (USD ADV)"
            value={params.minAdvUsd}
            onChange={(value) => update({ minAdvUsd: value })}
            error={errors.minAdvUsd}
            help="median daily traded value"
            step="10000"
          />
        </div>
        <button
          type="button"
          onClick={runOptimize}
          disabled={optimize.isPending}
          className="mt-3 rounded-small bg-primary-600 px-4 py-1.5 text-small font-medium text-white hover:bg-primary-700 focus:outline-focus disabled:opacity-50"
        >
          Optimize
        </button>
        {candidates.length > 0 && (
          <p className="mt-2 text-tiny text-default-500">
            Portfolio candidates from company pages: {candidates.join(", ")} — the optimizer
            draws from the full scored pool; candidates are a starting point for research.
          </p>
        )}
      </section>

      {blockedDetail && (
        <PanelErrorCard
          message={blockedDetail}
          correlationId="portfolio-optimize"
          onRetry={runOptimize}
        />
      )}

      {optimize.isPending && (
        <p role="status" className="text-small text-default-500">
          Optimizing…
        </p>
      )}

      {result && (
        <>
          <section
            aria-label="Portfolio metrics"
            className="rounded-large border-1 border-default-200 bg-content1 p-4 shadow-small"
          >
            <header className="mb-2 flex items-center justify-between gap-2">
              <h3 className="text-medium font-medium">Metrics</h3>
              <HowToRead text={HELP.portfolioMetrics} />
            </header>
            <dl className="grid grid-cols-2 gap-2 text-small md:grid-cols-4">
              <div>
                <dt className="text-default-500">Expected return</dt>
                <dd className="tabular-nums">{formatWeight(result.metrics.exp_return ?? 0)}</dd>
              </div>
              <div>
                <dt className="text-default-500">Expected volatility</dt>
                <dd className="tabular-nums">{formatWeight(result.metrics.exp_vol ?? 0)}</dd>
              </div>
              <div>
                <dt className="text-default-500">Sharpe ratio</dt>
                <dd className="tabular-nums">{(result.metrics.sharpe ?? 0).toFixed(2)}</dd>
              </div>
              <div>
                <dt className="text-default-500">Effective positions</dt>
                <dd className="tabular-nums">{(result.metrics.effective_n ?? 0).toFixed(1)}</dd>
              </div>
            </dl>
          </section>

          <AllocationTable holdings={result.holdings} />

          <section
            aria-label="Why this portfolio"
            className="rounded-large border-1 border-default-200 bg-content1 p-4 shadow-small"
          >
            <header className="mb-2 flex items-center justify-between gap-2">
              <h3 className="text-medium font-medium">Why this portfolio</h3>
              <HowToRead text={HELP.allocationTable} />
            </header>
            <p className="text-small">{result.explanation}</p>
            {result.binding_constraints && result.binding_constraints.length > 0 && (
              <ul className="mt-2 list-disc pl-5 text-small text-default-600">
                {result.binding_constraints.map((constraint) => (
                  <li key={constraint}>{constraint}</li>
                ))}
              </ul>
            )}
            {result.dropped.length > 0 && (
              <p className="mt-2 text-small text-default-600">
                Dropped below the minimum weight: {result.dropped.join(", ")}.
              </p>
            )}
            <p className="mt-2 text-tiny text-default-500">
              Model estimates, not advice.
            </p>
          </section>

          {result.frontier && result.frontier.length > 0 && (
            <FrontierChart points={result.frontier} />
          )}

          {result.correlation && <CorrelationHeatmap correlation={result.correlation} />}

          <div>
            <button
              type="button"
              onClick={exportCsv}
              className="rounded-small border-1 border-default-300 px-3 py-1 text-small hover:bg-default-100 focus:outline-focus"
            >
              Export CSV
            </button>
          </div>
        </>
      )}

      <section
        aria-label="Saved portfolios"
        className="rounded-large border-1 border-default-200 bg-content1 p-4 shadow-small"
      >
        <h3 className="text-medium font-medium">Saved portfolios</h3>
        {savedList.isLoading && (
          <p role="status" className="text-small text-default-500">
            Loading…
          </p>
        )}
        {savedList.data && savedList.data.portfolios.length === 0 && (
          <p className="text-small text-default-500">
            No saved portfolios yet — run the optimizer above to create one.
          </p>
        )}
        {savedList.data && savedList.data.portfolios.length > 0 && (
          <ul className="text-small">
            {savedList.data.portfolios.map((portfolio) => (
              <li key={portfolio.portfolio_id} className="border-b-1 border-default-100 py-1">
                <span className="font-medium">{portfolio.portfolio_id}</span> ·{" "}
                {portfolio.universe} · {portfolio.n_holdings} holdings ·{" "}
                {new Date(portfolio.created_at).toLocaleDateString()}
              </li>
            ))}
          </ul>
        )}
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
  frontier: {
    kind: "min_vol" | "max_sharpe" | "user";
    exp_return: number;
    exp_vol: number;
    sharpe: number;
    weights: Record<string, number>;
  }[] | null;
  correlation: {
    tickers: string[];
    matrix: number[][];
  } | null;
  explanation: string;
  binding_constraints: string[] | null;
  dropped: string[];
};
