/**
 * PanelErrorCard (P2.10, design §4.8).
 *
 * Section-level failure: only this panel shows an error card — siblings
 * render normally. Variants: `error` (section failure) and `stale`
 * (provider outage: amber "showing last synced data" banner). The
 * correlation ID is always shown for support.
 */
import {
  ArrowsRotateRight,
  CircleExclamation,
  ClockArrowRotateLeft,
} from "@gravity-ui/icons";
import { Button } from "@heroui/react";

interface PanelErrorCardProps {
  message: string;
  correlationId: string;
  onRetry?: () => void;
  /** `stale` renders the amber provider-outage banner (§4.8). */
  variant?: "error" | "stale";
}

/**
 * Inline error card for one dashboard panel.
 */
export function PanelErrorCard({
  message,
  correlationId,
  onRetry,
  variant = "error",
}: PanelErrorCardProps) {
  const stale = variant === "stale";
  const tone = stale
    ? "bg-warning-soft/70 text-warning-soft-foreground border-warning/30"
    : "bg-danger-soft/70 text-danger-soft-foreground border-danger/30";
  return (
    <div
      role={stale ? "status" : "alert"}
      className={`flex items-start gap-3 rounded-2xl border p-4 ${tone}`}
    >
      <span className="mt-0.5 shrink-0">
        {stale ? (
          <ClockArrowRotateLeft className="size-5" />
        ) : (
          <CircleExclamation className="size-5" />
        )}
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <p className="text-sm font-medium">{message}</p>
        {correlationId && (
          <p className="text-xs opacity-80">
            Correlation ID:{" "}
            <code className="rounded bg-black/5 px-1 py-0.5 font-mono">
              {correlationId}
            </code>
          </p>
        )}
      </div>
      {onRetry && (
        <Button
          size="sm"
          variant="secondary"
          onPress={onRetry}
          className="shrink-0"
        >
          <ArrowsRotateRight className="size-4" />
          Retry
        </Button>
      )}
    </div>
  );
}
