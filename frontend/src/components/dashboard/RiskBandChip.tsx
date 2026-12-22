/**
 * RiskBandChip (P2.12, design §4.2): annualized-volatility bucket shown
 * as a chip with the exact number — never color-only (a11y rule).
 */
import { Chip } from "@heroui/react";

interface RiskBandChipProps {
  band: "Low" | "Moderate" | "High";
  /** Annualized volatility as a decimal fraction; null = unknown. */
  annualizedVol: number | null;
}

const BAND_COLOR = {
  Low: "success",
  Moderate: "warning",
  High: "danger",
} as const;

export function RiskBandChip({ band, annualizedVol }: RiskBandChipProps) {
  return (
    <Chip
      size="sm"
      variant="soft"
      color={BAND_COLOR[band] ?? "default"}
      className="gap-1.5"
    >
      <span className="size-1.5 rounded-full bg-current" aria-hidden="true" />
      <span>{band}</span>
      <span className="num opacity-75">
        {annualizedVol !== null && annualizedVol !== undefined
          ? `${(annualizedVol * 100).toFixed(1)}%`
          : "N/A"}
      </span>
    </Chip>
  );
}
