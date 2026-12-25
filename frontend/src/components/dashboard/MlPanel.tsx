/**
 * MlPanel — initialise, evaluate and choose whether to use the ML model.
 *
 * Shows the initialise control with live progress, how well the last
 * trained model predicted past years (AUC per test year against the
 * quality gate, feature importance) and the switches deciding whether the
 * ML pillar is used in the ranking. Renders nothing while the status is
 * loading or unavailable, so it never blocks or breaks the dashboard.
 */
import { ArrowsRotateRight } from "@gravity-ui/icons";
import { Button, Card, Chip, Label, Switch } from "@heroui/react";
import { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { MlFold, MlModel, MlModelStatus } from "../../api/ml";
import type { PipelineState } from "../../api/pipeline";
import { isActiveState } from "../../api/pipeline";
import { HELP } from "../../content/help";
import { useMl } from "../../hooks/useMl";
import { HowToRead } from "../charts/HowToRead";
import { ChartTooltip } from "../charts/ChartTooltip";
import { DataTableFallback } from "../charts/DataTableFallback";
import {
  AXIS_PROPS,
  GRID_PROPS,
  prefersReducedMotion,
} from "../charts/chartTheme";
import { SectionCard } from "../ui/SectionCard";
import { RunProgress } from "./RunProgress";

/** AUC of a model with no skill (a coin flip). */
const COIN_FLIP_AUC = 0.5;
const NOT_AVAILABLE = "N/A";
const SINGLE_CLASS_REASON = "single-class test year";

const VERDICT: Record<
  MlModelStatus,
  { label: string; color: "success" | "warning" | "default" }
> = {
  ok: { label: "Passed quality gate", color: "success" },
  below_gate: { label: "Below quality gate", color: "warning" },
  skipped: { label: "Not trained", color: "default" },
};

const LAST_RUN_SUMMARY: Partial<Record<PipelineState, string>> = {
  completed: "Last run completed",
  stopped: "Last run stopped",
  failed: "Last run failed",
};

function formatAuc(value: number | null): string {
  return value === null ? NOT_AVAILABLE : value.toFixed(2);
}

function formatCount(value: number): string {
  return value.toLocaleString("en-US");
}

function formatPercent(value: number | null): string {
  return value === null ? NOT_AVAILABLE : `${(value * 100).toFixed(1)}%`;
}

/** Colour of a year's bar relative to the gate (labels carry the meaning). */
function barColor(auc: number | null, gate: number): string {
  if (auc === null) return "var(--muted)";
  if (auc >= gate) return "var(--success)";
  return auc > COIN_FLIP_AUC ? "var(--warning)" : "var(--danger)";
}

interface YearAucChartProps {
  folds: MlFold[];
  gate: number;
}

/** Per-test-year AUC bars with reference lines at the gate and at 0.5. */
function YearAucChart({ folds, gate }: YearAucChartProps) {
  const reducedMotion = prefersReducedMotion();
  const data = folds.map((fold) => ({
    year: String(fold.test_year),
    auc: fold.auc,
    aucText:
      fold.auc === null
        ? `${NOT_AVAILABLE} (${SINGLE_CLASS_REASON})`
        : fold.auc.toFixed(2),
  }));
  const missing = folds.filter((fold) => fold.auc === null);

  return (
    <Card className="bg-surface-secondary gap-2 p-4">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">AUC per test year</h3>
        <HowToRead text={HELP.mlYearChart} />
      </div>
      <div
        role="img"
        aria-label={`AUC per test year: ${data
          .map((d) => `${d.year} ${d.aucText}`)
          .join(
            ", ",
          )}; quality gate ${gate.toFixed(2)}, coin flip ${COIN_FLIP_AUC.toFixed(2)}`}
      >
        <ResponsiveContainer width="100%" height={200}>
          <BarChart
            data={data}
            margin={{ top: 16, right: 8, left: -24, bottom: 0 }}
          >
            <CartesianGrid {...GRID_PROPS} />
            <XAxis dataKey="year" {...AXIS_PROPS} />
            <YAxis {...AXIS_PROPS} domain={[0, 1]} ticks={[0, 0.5, 1]} />
            <Tooltip
              cursor={{ fill: "var(--surface-secondary)", radius: 6 }}
              content={
                <ChartTooltip
                  labelFormatter={(label) => `Test year ${String(label)}`}
                  valueFormatter={(value) => formatAuc(Number(value))}
                />
              }
            />
            <ReferenceLine
              y={gate}
              stroke="var(--success)"
              strokeDasharray="4 4"
              label={{
                value: `Gate ${gate.toFixed(2)}`,
                position: "insideTopRight",
                fill: "var(--muted)",
                fontSize: 11,
              }}
            />
            <ReferenceLine
              y={COIN_FLIP_AUC}
              stroke="var(--muted)"
              strokeDasharray="2 4"
              label={{
                value: `Coin flip ${COIN_FLIP_AUC.toFixed(1)}`,
                position: "insideBottomRight",
                fill: "var(--muted)",
                fontSize: 11,
              }}
            />
            <Bar
              dataKey="auc"
              name="AUC"
              radius={[6, 6, 2, 2]}
              isAnimationActive={!reducedMotion}
              label={{
                position: "top",
                fill: "var(--foreground)",
                fontSize: 11,
                formatter: (value: unknown) =>
                  typeof value === "number" ? value.toFixed(2) : "",
              }}
            >
              {data.map((point, index) => (
                <Cell
                  key={point.year}
                  fill={barColor(folds[index]?.auc ?? null, gate)}
                />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
      {missing.length > 0 && (
        <ul className="text-muted text-xs">
          {missing.map((fold) => (
            <li key={fold.test_year}>
              {fold.test_year}: {NOT_AVAILABLE} — {SINGLE_CLASS_REASON}
            </li>
          ))}
        </ul>
      )}
      <DataTableFallback
        caption="AUC per test year"
        points={data}
        xKey="year"
        yKey="aucText"
        xLabel="Test year"
        yLabel="AUC"
      />
    </Card>
  );
}

/** Compact top-N feature importance list: name, bar and percentage. */
function FeatureImportanceList({ model }: { model: MlModel }) {
  return (
    <Card className="bg-surface-secondary gap-2 p-4">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">Top features</h3>
        <HowToRead text={HELP.mlFeatureImportance} />
      </div>
      <ul
        aria-label="Top features by importance"
        className="flex flex-col gap-1.5 text-sm"
      >
        {model.feature_importance.map((item) => (
          <li
            key={item.feature}
            className="grid grid-cols-[minmax(0,10rem)_1fr_3.5rem] items-center gap-2"
          >
            <span className="truncate" title={item.feature}>
              {item.feature}
            </span>
            <span className="bg-default h-2 rounded-full" aria-hidden="true">
              <span
                className="bg-accent block h-2 rounded-full"
                style={{
                  width: `${Math.round(Math.min(1, Math.max(0, item.importance)) * 100)}%`,
                }}
              />
            </span>
            <span className="text-muted text-right tabular-nums">
              {formatPercent(item.importance)}
            </span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** The ML model panel for the dashboard. */
export function MlPanel() {
  const ml = useMl();
  const [showDetails, setShowDetails] = useState(false);
  const { status } = ml;

  if (status === undefined) return null;

  const { model, settings, run } = status;
  const isActive = isActiveState(run.state);
  const isStopping = run.state === "stopping";
  const summary = LAST_RUN_SUMMARY[run.state];
  const showOverride = model !== null && model.status === "below_gate";

  const actions = isActive ? (
    <>
      {run.stages.length > 0 && (
        <Button
          size="sm"
          variant="ghost"
          aria-expanded={showDetails}
          onPress={() => setShowDetails((value) => !value)}
        >
          {showDetails ? "Hide details" : "Show details"}
        </Button>
      )}
      <Button
        size="sm"
        variant="danger-soft"
        onPress={ml.stop}
        isDisabled={ml.isActionPending || isStopping}
      >
        {isStopping ? "Stopping…" : "Stop"}
      </Button>
    </>
  ) : (
    <Button
      size="sm"
      variant="primary"
      onPress={ml.start}
      isDisabled={ml.isActionPending}
    >
      <ArrowsRotateRight className="size-4" />
      {model === null ? "Initialize ML model" : "Re-train ML model"}
    </Button>
  );

  return (
    <SectionCard
      title="ML model"
      help={HELP.mlPanel}
      actions={actions}
      aria-label="ML model"
    >
      <div className="flex flex-col gap-4">
        {!isActive && summary && (
          <p className="text-muted text-sm">{summary}</p>
        )}
        {!isActive && run.state === "failed" && run.last_error && (
          <p className="text-danger text-sm">{run.last_error}</p>
        )}
        {isStopping && (
          <p className="text-muted text-xs">
            Stopping — this finishes the current step first.
          </p>
        )}

        {isActive && (
          <RunProgress
            status={run}
            progressLabel="ML initialization progress"
            stagesLabel="ML initialization stages"
            showDetails={showDetails}
          />
        )}

        {model === null && !isActive && (
          <p className="text-muted text-sm">{HELP.mlEmptyState}</p>
        )}

        {model !== null && (
          <section
            aria-label="Model performance"
            className="flex flex-col gap-4"
          >
            <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
              <div className="flex flex-col gap-1">
                <Chip
                  size="sm"
                  variant="soft"
                  color={VERDICT[model.status].color}
                >
                  {VERDICT[model.status].label}
                </Chip>
                {model.reason && (
                  <p className="text-muted max-w-prose text-sm">
                    {model.reason}
                  </p>
                )}
              </div>
              <div className="flex items-center gap-1">
                <p className="text-xl font-semibold tabular-nums">
                  AUC {formatAuc(model.mean_auc)} · gate{" "}
                  {model.gate_auc.toFixed(2)}
                </p>
                <HowToRead text={HELP.mlAuc} />
                <HowToRead text={HELP.mlQualityGate} />
              </div>
              <dl className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
                <div>
                  <dt className="text-muted">Rows trained</dt>
                  <dd className="font-medium tabular-nums">
                    {formatCount(model.rows_train)}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted">Stocks scored</dt>
                  <dd className="font-medium tabular-nums">
                    {formatCount(model.tickers_scored)}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted">
                    Share with a 1-year return ≥ 10%
                  </dt>
                  <dd className="font-medium tabular-nums">
                    {formatPercent(model.positive_rate)}
                  </dd>
                </div>
              </dl>
            </div>

            {model.folds.length > 0 && (
              <div className="grid gap-4 lg:grid-cols-2">
                <YearAucChart folds={model.folds} gate={model.gate_auc} />
                {model.feature_importance.length > 0 && (
                  <FeatureImportanceList model={model} />
                )}
              </div>
            )}
          </section>
        )}

        <div className="border-border/60 flex flex-col gap-2 border-t pt-3">
          <div className="flex items-center gap-1">
            <Switch
              isSelected={settings.enabled}
              onChange={(enabled) => ml.saveSettings({ ...settings, enabled })}
            >
              <Switch.Content>
                <Switch.Control>
                  <Switch.Thumb />
                </Switch.Control>
                <Label>Use the ML model in the ranking</Label>
              </Switch.Content>
            </Switch>
            <HowToRead text={HELP.mlUseModel} />
          </div>
          {showOverride && (
            <Switch
              isSelected={settings.override_gate}
              onChange={(override_gate) =>
                ml.saveSettings({ ...settings, override_gate })
              }
            >
              <Switch.Content>
                <Switch.Control>
                  <Switch.Thumb />
                </Switch.Control>
                <Label>Use it even though it is below the quality gate</Label>
              </Switch.Content>
            </Switch>
          )}
          <p className="text-sm">
            <strong className="font-medium">
              {status.effective ? "In use" : "Not used"}
            </strong>
            <span className="text-muted">: {status.effective_reason}</span>
          </p>
        </div>

        {ml.actionError && (
          <p role="alert" className="text-danger text-sm">
            {ml.actionError}
          </p>
        )}
      </div>
    </SectionCard>
  );
}
