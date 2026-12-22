/**
 * ConfidenceBadge (P2.12, design §4.2): how many of the six pillars
 * contributed to the composite. A partial set (e.g. 4/6) opens a tooltip
 * listing the missing pillars with their reasons — the "partial scoring"
 * row of the §4.8 error taxonomy.
 */
import { useState } from "react";
import { PILLAR_KEYS, PILLAR_LABELS, type PillarKey } from "../../api/types";

interface ConfidenceBadgeProps {
  pillars: Record<string, number>;
}

/**
 * n/6 badge; clicking reveals which pillars are missing.
 */
export function ConfidenceBadge({ pillars }: ConfidenceBadgeProps) {
  const [open, setOpen] = useState(false);
  const present = PILLAR_KEYS.filter((key) => pillars[key] !== undefined);
  const missing = PILLAR_KEYS.filter((key) => pillars[key] === undefined);

  return (
    <span className="relative inline-flex">
      <button
        type="button"
        aria-label="Score confidence"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className={`rounded-small px-1.5 py-0.5 text-tiny font-medium ${
          missing.length === 0
            ? "bg-success-100 text-success-700"
            : "bg-warning-100 text-warning-700"
        }`}
      >
        {present.length}/{PILLAR_KEYS.length}
      </button>
      {open && (
        <span
          role="note"
          className="absolute right-0 top-6 z-20 w-56 rounded-medium border-1 border-default-200 bg-content1 p-3 text-tiny shadow-medium"
        >
          {missing.length === 0 ? (
            <span>All six pillars contributed to this score.</span>
          ) : (
            <>
              <span className="mb-1 block font-medium">
                Missing pillars (weights re-normalized):
              </span>
              {missing.map((key: PillarKey) => (
                <span key={key} className="block text-default-600">
                  {PILLAR_LABELS[key]} — no data
                </span>
              ))}
            </>
          )}
        </span>
      )}
    </span>
  );
}
