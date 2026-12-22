/**
 * RankChangeArrow — ▲/▼ vs the previous run (P5.5, design §4.2).
 *
 * The arrow always carries the number (never color-only); "—" when the
 * company is new to the ranking or the rank is unchanged.
 */
interface RankChangeArrowProps {
  rankChange: number | null | undefined;
}

export function RankChangeArrow({ rankChange }: RankChangeArrowProps) {
  if (rankChange === null || rankChange === undefined || rankChange === 0) {
    return <span className="text-muted">—</span>;
  }
  const up = rankChange > 0;
  return (
    <span
      className={`num inline-flex items-center gap-0.5 rounded-full px-1.5 py-0.5 text-xs font-semibold ${
        up
          ? "bg-success-soft text-success-soft-foreground"
          : "bg-danger-soft text-danger-soft-foreground"
      }`}
      aria-label={`rank ${up ? "up" : "down"} ${Math.abs(rankChange)}`}
    >
      <span aria-hidden="true">{up ? "▲ " : "▼ "}</span>
      {Math.abs(rankChange)}
    </span>
  );
}
