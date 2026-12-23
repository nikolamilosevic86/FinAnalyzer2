/**
 * Display formatting helpers (design §5.1.5 currency rules).
 *
 * Every user-visible number is locale-formatted in the security's
 * reporting currency; percentages carry one decimal; missing data is
 * "N/A" — never 0 or blank.
 */

/** Format a currency amount in the given reporting currency (2 decimals). */
export function formatCurrency(value: number, currency: string): string {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency,
  }).format(value);
}

/** Format a large currency amount compactly (e.g. $3.00T, €1.50B). */
export function formatCurrencyCompact(value: number, currency: string): string {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency,
    notation: "compact",
    maximumFractionDigits: 2,
  }).format(value);
}

/** Format a decimal fraction as a percentage with one decimal (0.32 → 32.0%). */
export function formatPercent(fraction: number): string {
  return `${(fraction * 100).toFixed(1)}%`;
}

/** Format a delta percentage with an explicit sign (+3.0% / −1.2%). */
export function formatDeltaPercent(deltaPct: number): string {
  const fixed = (deltaPct * 100).toFixed(1);
  return deltaPct > 0 ? `+${fixed}%` : `${fixed}%`;
}

/** Format a signed one-decimal number (+12.3 / −4.0). */
export function formatSigned(value: number): string {
  const fixed = value.toFixed(1);
  return value > 0 ? `+${fixed}` : fixed;
}

/**
 * Format a date-only ISO string ("YYYY-MM-DD") as that calendar day.
 *
 * `new Date("YYYY-MM-DD")` parses as UTC midnight, so formatting it in the
 * viewer's local zone shows the previous day west of UTC. Formatting in
 * UTC keeps the label on the intended trading/publication day.
 *
 * Args:
 *   iso: Date-only ISO string (a full ISO timestamp is also accepted).
 *   options: Intl date options (e.g. `{ dateStyle: "medium" }`).
 *
 * Returns:
 *   The en-US formatted date, or the input unchanged when unparseable.
 */
export function formatIsoDate(
  iso: string,
  options: Intl.DateTimeFormatOptions,
): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString("en-US", { ...options, timeZone: "UTC" });
}
