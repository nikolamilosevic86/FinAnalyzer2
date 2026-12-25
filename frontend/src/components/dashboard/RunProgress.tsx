/**
 * RunProgress — shared progress display for background runs (the data
 * pipeline and the ML initialise run): a progress bar with the running
 * stages and a per-stage status list.
 */
import { Chip, ProgressBar } from "@heroui/react";
import type { PipelineStatus, StageStatus } from "../../api/pipeline";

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

/** Format `done/total` (or just `done` when the total is unknown). */
function formatCount(done: number, total: number): string {
  return total > 0 ? `${done}/${total}` : String(done);
}

/** Whether a stage has ended (its failed count is final). */
function isFinishedStage(status: StageStatus): boolean {
  return status === "done" || status === "skipped" || status === "failed";
}

/**
 * Label of what a run is doing now. Stages may run in parallel: lists
 * every running stage, falling back to `current_stage` when none is
 * marked running.
 */
function currentStageLabel(status: PipelineStatus): string | null {
  const running = status.stages
    .filter((stage) => stage.status === "running")
    .map((stage) => `${stage.label} ${formatCount(stage.done, stage.total)}`)
    .join(" · ");
  return (
    running ||
    (status.stages.find((stage) => stage.name === status.current_stage)
      ?.label ??
      status.current_stage)
  );
}

interface RunProgressProps {
  status: PipelineStatus;
  /** Accessible name of the progress bar. */
  progressLabel: string;
  /** Accessible name of the stage list. */
  stagesLabel: string;
  /** Whether the per-stage list is expanded. */
  showDetails: boolean;
}

/**
 * Progress bar for a run plus (optionally) its per-stage list.
 */
export function RunProgress({
  status,
  progressLabel,
  stagesLabel,
  showDetails,
}: RunProgressProps) {
  const percent = Math.round(Math.min(1, Math.max(0, status.progress)) * 100);
  const currentLabel = currentStageLabel(status);

  return (
    <div className="flex flex-col gap-2">
      <ProgressBar
        aria-label={progressLabel}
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
        <ul aria-label={stagesLabel} className="flex flex-col gap-1.5 text-sm">
          {status.stages.map((stage) => (
            <li key={stage.name} className="flex flex-wrap items-center gap-2">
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
  );
}
