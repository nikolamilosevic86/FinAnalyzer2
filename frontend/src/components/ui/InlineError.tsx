/**
 * Inline (chart-sized) error state with an optional Retry action.
 */
import { ArrowsRotateRight, TriangleExclamation } from "@gravity-ui/icons";
import { Button } from "@heroui/react";

interface InlineErrorProps {
  message: string;
  onRetry?: (() => void) | undefined;
  height?: number;
}

export function InlineError({
  message,
  onRetry,
  height = 256,
}: InlineErrorProps) {
  return (
    <div
      role="alert"
      className="bg-warning-soft/60 text-warning-soft-foreground flex w-full flex-col items-center justify-center gap-3 rounded-2xl px-6 text-center"
      style={{ minHeight: height }}
    >
      <span className="bg-warning-soft grid size-10 place-items-center rounded-full">
        <TriangleExclamation className="size-5" />
      </span>
      <p className="text-sm font-medium">{message}</p>
      {onRetry && (
        <Button size="sm" variant="secondary" onPress={onRetry}>
          <ArrowsRotateRight className="size-4" />
          Retry
        </Button>
      )}
    </div>
  );
}
