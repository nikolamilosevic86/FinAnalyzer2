/**
 * PipelinePanel — the "Refresh all data" control and live progress of the
 * background data pipeline. Compact by design: one row of controls, a
 * progress bar while a run is active, and a collapsible per-stage list.
 */
import { ArrowsRotateRight } from "@gravity-ui/icons";
import { Button, Card } from "@heroui/react";
import { useState } from "react";
import type { PipelineState } from "../../api/pipeline";
import { isActiveState } from "../../api/pipeline";
import { HELP } from "../../content/help";
import { usePipeline } from "../../hooks/usePipeline";
import { HowToRead } from "../charts/HowToRead";
import { RunProgress } from "./RunProgress";

const LAST_RUN_SUMMARY: Partial<Record<PipelineState, string>> = {
  completed: "Last run completed",
  stopped: "Last run stopped",
  failed: "Last run failed",
};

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
  const summary = LAST_RUN_SUMMARY[state];
  return (
    <Card
      className="border-border/60 w-full gap-3 border p-4"
      aria-label="Data refresh"
      role="region"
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
        <RunProgress
          status={status}
          progressLabel="Refresh progress"
          stagesLabel="Pipeline stages"
          showDetails={showDetails}
        />
      )}

      {pipeline.actionError && (
        <p role="alert" className="text-danger text-sm">
          {pipeline.actionError}
        </p>
      )}
    </Card>
  );
}
