/**
 * ScoreBadge (P2.12, design §4.2): composite score + letter grade.
 * The exact score is always shown next to the grade — never color-only.
 * A company without a score yet shows "N/A" with the reason as text.
 */
import { HELP } from "../../content/help";
import { GRADE_TONE } from "../charts/chartTheme";

interface ScoreBadgeProps {
  /** Composite score 0–100; null while the company is not scored yet. */
  score: number | null;
  /** Letter grade; null while the company is not scored yet. */
  grade: string | null;
}

export function ScoreBadge({ score, grade }: ScoreBadgeProps) {
  if (score === null || grade === null) {
    return (
      <span className="inline-flex items-center gap-2">
        <span className="num text-muted text-sm font-semibold">N/A</span>
        <span className="text-muted text-xs">{HELP.notScoredYet}</span>
      </span>
    );
  }
  const tone = GRADE_TONE[grade] ?? "bg-default text-foreground ring-border";
  return (
    <span className="inline-flex items-center gap-2">
      <span className="num text-sm font-semibold">{score.toFixed(1)}</span>
      <span
        className={`grid size-6 place-items-center rounded-lg text-xs font-bold ring-1 ring-inset ${tone}`}
      >
        {grade}
      </span>
    </span>
  );
}
