/**
 * ConfidenceBadge (P2.12, design §4.2): how many of the six pillars
 * contributed to the composite. A partial set (e.g. 4/6) opens a popover
 * listing the missing pillars with their reasons — the "partial scoring"
 * row of the §4.8 error taxonomy.
 */
import { CircleCheckFill, CircleExclamation } from "@gravity-ui/icons";
import { Button, Popover } from "@heroui/react";
import { PILLAR_KEYS, PILLAR_LABELS, type PillarKey } from "../../api/types";

interface ConfidenceBadgeProps {
  pillars: Record<string, number>;
}

/**
 * n/6 badge; pressing reveals which pillars are missing.
 */
export function ConfidenceBadge({ pillars }: ConfidenceBadgeProps) {
  const present = PILLAR_KEYS.filter((key) => pillars[key] !== undefined);
  const missing = PILLAR_KEYS.filter((key) => pillars[key] === undefined);
  const complete = missing.length === 0;

  return (
    <Popover>
      <Button
        size="sm"
        variant="ghost"
        aria-label="Score confidence"
        className={`h-7 min-w-0 gap-1.5 rounded-full px-2.5 text-xs font-semibold ${
          complete
            ? "bg-success-soft text-success-soft-foreground"
            : "bg-warning-soft text-warning-soft-foreground"
        }`}
      >
        <span className="flex gap-0.5" aria-hidden="true">
          {PILLAR_KEYS.map((key) => (
            <span
              key={key}
              className={`h-2.5 w-1 rounded-full ${pillars[key] !== undefined ? "bg-current" : "bg-current opacity-25"}`}
            />
          ))}
        </span>
        <span className="num">
          {present.length}/{PILLAR_KEYS.length}
        </span>
      </Button>
      <Popover.Content placement="bottom" className="w-64">
        <Popover.Dialog>
          <Popover.Arrow />
          <div role="note" className="text-sm">
            {complete ? (
              <span className="flex items-center gap-2">
                <CircleCheckFill className="text-success size-4" />
                All six pillars contributed to this score.
              </span>
            ) : (
              <>
                <span className="mb-2 block font-semibold">
                  Missing pillars (weights re-normalized):
                </span>
                {missing.map((key: PillarKey) => (
                  <span
                    key={key}
                    className="text-muted flex items-center gap-2 py-0.5"
                  >
                    <CircleExclamation className="text-warning size-3.5" />
                    {PILLAR_LABELS[key]} — no data
                  </span>
                ))}
              </>
            )}
          </div>
        </Popover.Dialog>
      </Popover.Content>
    </Popover>
  );
}
