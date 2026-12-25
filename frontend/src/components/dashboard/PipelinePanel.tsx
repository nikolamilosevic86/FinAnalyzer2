/**
 * PipelinePanel — the "Refresh all data" control and live progress of the
 * background data pipeline. Compact by design: one row of controls, a
 * progress bar while a run is active, and a collapsible per-stage list.
 */
import { ArrowsRotateRight } from "@gravity-ui/icons";
import { Button, Card, Chip, ProgressBar } from "@heroui/react";
import { useState } from "react";
import type { PipelineState, StageStatus } from "../../api/pipeline";
import { isActiveState } from "../../api/pipeline";
import { HELP } from "../../content/help";
import { usePipeline } from "../../hooks/usePipeline";
import { HowToRead } from "../charts/HowToRead";

const STAGE_STATUS_LABEL: Record<StageStatus, string> = {
  pending: "Pending",
  running: "Running",
  done: "Done",
  skipped: "Skipped",
  failed: "Failed",
};

const STAGE_STATUS_COLOR: Record<
  StageStatus,
  "default" | "accent" | "success" | "danger"
> = {
  pending: "default",
  running: "accent",
  done: "success",
  skipped: "default",
  failed: "danger",
};

const LAST_RUN_SUMMARY: Partial<Record<PipelineState, string>> = {
  completed: "Last run completed",
  stopped: "Last run stopped",
  failed: "Last run failed",
};

/** Format `done/total` (or just `done` when the total is unknown). */
function formatCount(done: number, total: number): string {
  return total > 0 ? `${done}/${total}` : String(done);
}

/** Whether a stage has ended (its failed count is final). */
function isFinishedStage(status: StageStatus): boolean {
  return status === "done" || status === "skipped" || status === "failed";
}

/**
 * Pipeline control panel. Renders nothing while the status is loading or
 * unavailable, so it never blocks or breaks the dashboard.
 */
export function PipelinePanel() {
  const pipeline = usePipeline();
  const [showDetails, setShowDetails] = useState(false);
  const { status } = pipeline;

  if (status === undefined) return null;

  const { state } = status;
  const isActive = isActiveState(state);
  const isTransitioning = state === "pausing" || state === "stopping";
  const percent = Math.round(Math.min(1, Math.max(0, status.progress)) * 100);
  const summary = LAST_RUN_SUMMARY[state];
  // Stages run in parallel: list every running stage, and fall back to
  // current_stage only when none is marked running.
  const runningSummary = status.stages
    .filter((stage) => stage.status === "running")
    .map((stage) => `${stage.label} ${formatCount(stage.done, stage.total)}`)
    .join(" · ");
  const currentLabel =
    runningSummary ||
    (status.stages.find((stage) => stage.name === status.current_stage)
      ?.label ??
      status.current_stage);

  return (
    <Card
      className="border-border/60 w-full gap-3 border p-4"
      aria-label="Data refresh"
    >
      <div className="flex flex-wrap items-center gap-2">
        {isActive ? (
          <>
            {state === "paused" ? (
              <Button
                size="sm"
                variant="primary"
                onPress={pipeline.resume}
                isDisabled={pipeline.isActionPending}
              >
                Resume
              </Button>
            ) : (
              <Button
                size="sm"
                variant="secondary"
                onPress={pipeline.pause}
                isDisabled={pipeline.isActionPending || isTransitioning}
              >
                {state === "pausing" ? "Pausing…" : "Pause"}
              </Button>
            )}
            <Button
              size="sm"
              variant="danger-soft"
              onPress={pipeline.stop}
              isDisabled={pipeline.isActionPending || isTransitioning}
            >
              {state === "stopping" ? "Stopping…" : "Stop"}
            </Button>
          </>
        ) : (
          <Button
            size="sm"
            variant="primary"
            onPress={pipeline.start}
            isDisabled={pipeline.isActionPending}
          >
            <ArrowsRotateRight className="size-4" />
            Refresh all data
          </Button>
        )}
        <HowToRead text={HELP.pipeline} />
        {!isActive && summary && (
          <span className="text-muted text-sm">{summary}</span>
        )}
        {isActive && status.stages.length > 0 && (
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto"
            aria-expanded={showDetails}
            onPress={() => setShowDetails((value) => !value)}
          >
            {showDetails ? "Hide details" : "Show details"}
          </Button>
        )}
      </div>

      {!isActive && state === "failed" && status.last_error && (
        <p className="text-danger text-sm">{status.last_error}</p>
      )}

      {isTransitioning && (
        <p className="text-muted text-xs">
          {state === "pausing"
            ? "Pausing — this finishes the current batch first."
            : "Stopping — this finishes the current batch first."}
        </p>
      )}

      {isActive && (
        <div className="flex flex-col gap-2">
          <ProgressBar
            aria-label="Refresh progress"
            value={percent}
            minValue={0}
            maxValue={100}
          >
            <div className="flex items-center justify-between gap-3 text-sm">
              <span className="min-w-0 truncate">
                {currentLabel && (
                  <strong className="font-medium">{currentLabel}</strong>
                )}
                {status.message && (
                  <span className="text-muted">
                    {currentLabel ? " · " : ""}
                    {status.message}
                  </span>
                )}
              </span>
              <ProgressBar.Output />
            </div>
            <ProgressBar.Track>
              <ProgressBar.Fill />
            </ProgressBar.Track>
          </ProgressBar>

          {showDetails && (
            <ul
              aria-label="Pipeline stages"
              className="flex flex-col gap-1.5 text-sm"
            >
              {status.stages.map((stage) => (
                <li
                  key={stage.name}
                  className="flex flex-wrap items-center gap-2"
                >
                  <span className="min-w-24 font-medium">{stage.label}</span>
                  <Chip
                    size="sm"
                    variant="soft"
                    color={STAGE_STATUS_COLOR[stage.status]}
                  >
                    {STAGE_STATUS_LABEL[stage.status]}
                  </Chip>
                  <span className="text-muted tabular-nums">
                    {formatCount(stage.done, stage.total)}
                  </span>
                  {stage.failed > 0 && isFinishedStage(stage.status) && (
                    <span className="text-danger tabular-nums">
                      {stage.failed} failed
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {pipeline.actionError && (
        <p role="alert" className="text-danger text-sm">
          {pipeline.actionError}
        </p>
      )}
    </Card>
  );
}
