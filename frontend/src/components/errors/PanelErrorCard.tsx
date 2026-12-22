/**
 * PanelErrorCard (P2.10, design §4.8).
 *
 * Section-level failure: only this panel shows an error card — siblings
 * render normally. Variants: `error` (section failure) and `stale`
 * (provider outage: amber "showing last synced data" banner). The
 * correlation ID is always shown for support.
 */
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
  const tone =
    variant === "stale"
      ? "bg-warning-50 text-warning-700 border-warning-300"
      : "bg-danger-50 text-danger-700 border-danger-300";
  return (
    <div
      role={variant === "stale" ? "status" : "alert"}
      className={`flex flex-col gap-2 rounded-medium border-1 p-4 ${tone}`}
    >
      <p className="text-small">{message}</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="self-start rounded-small border-1 border-current px-3 py-1 text-small hover:bg-default-100"
        >
          Retry
        </button>
      )}
      {correlationId && (
        <p className="text-tiny text-default-500">
          Correlation ID: <code>{correlationId}</code>
        </p>
      )}
    </div>
  );
}
