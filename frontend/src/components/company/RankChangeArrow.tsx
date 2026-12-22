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
    return <span className="text-default-400">—</span>;
  }
  return (
    <span
      className="tabular-nums"
      aria-label={`rank ${rankChange > 0 ? "up" : "down"} ${Math.abs(rankChange)}`}
    >
      <span aria-hidden="true">{rankChange > 0 ? "▲ " : "▼ "}</span>
      {Math.abs(rankChange)}
    </span>
  );
}
