/**
 * RiskBandChip (P2.12, design §4.2): annualized-volatility bucket shown
 * as a chip with the exact number — never color-only (a11y rule).
 */
interface RiskBandChipProps {
  band: "Low" | "Moderate" | "High";
  /** Annualized volatility as a decimal fraction; null = unknown. */
  annualizedVol: number | null;
}

const BAND_TONE: Record<string, string> = {
  Low: "bg-success-100 text-success-700",
  Moderate: "bg-warning-100 text-warning-700",
  High: "bg-danger-100 text-danger-700",
};

export function RiskBandChip({ band, annualizedVol }: RiskBandChipProps) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-small px-1.5 py-0.5 text-tiny font-medium ${
        BAND_TONE[band] ?? "bg-default-100 text-default-700"
      }`}
    >
      <span>{band}</span>
      <span className="tabular-nums opacity-80">
        {annualizedVol !== null && annualizedVol !== undefined
          ? `${(annualizedVol * 100).toFixed(1)}%`
          : "N/A"}
      </span>
    </span>
  );
}
