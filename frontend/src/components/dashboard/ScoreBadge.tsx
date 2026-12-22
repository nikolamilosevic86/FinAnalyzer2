/**
 * ScoreBadge (P2.12, design §4.2): composite score + letter grade.
 * The exact score is always shown next to the grade — never color-only.
 */
import { GRADE_TONE } from "../charts/chartTheme";

interface ScoreBadgeProps {
  score: number;
  grade: string;
}

export function ScoreBadge({ score, grade }: ScoreBadgeProps) {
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
