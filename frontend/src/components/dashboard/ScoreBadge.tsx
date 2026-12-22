/**
 * ScoreBadge (P2.12, design §4.2): composite score + letter grade.
 * The exact score is always shown next to the grade — never color-only.
 */
interface ScoreBadgeProps {
  score: number;
  grade: string;
}

/** Grade → chip tone (HeroUI semantic tokens, not raw colors). */
const GRADE_TONE: Record<string, string> = {
  A: "bg-success-100 text-success-700",
  B: "bg-primary-100 text-primary-700",
  C: "bg-warning-100 text-warning-700",
  D: "bg-warning-200 text-warning-800",
  E: "bg-danger-100 text-danger-700",
};

export function ScoreBadge({ score, grade }: ScoreBadgeProps) {
  const tone = GRADE_TONE[grade] ?? "bg-default-100 text-default-700";
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className="font-medium tabular-nums">{score.toFixed(1)}</span>
      <span className={`rounded-small px-1.5 py-0.5 text-tiny font-semibold ${tone}`}>
        {grade}
      </span>
    </span>
  );
}
