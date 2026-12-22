/**
 * Sentiment display helpers (P4.6, design §4.6).
 *
 * The sentiment band thresholds and their three-channel rendering
 * (emoji + number + word — never color-only). Kept out of the component
 * file so react-refresh can hot-reload the component cleanly.
 */

/** Sentiment band thresholds (design §4.6): 🟢 > +0.15 / ⚪ / 🔴 < −0.15. */
const POSITIVE_THRESHOLD = 0.15;
const NEGATIVE_THRESHOLD = -0.15;

/** The emoji for a sentiment score's band. */
export function sentimentEmoji(score: number): string {
  if (score > POSITIVE_THRESHOLD) return "🟢";
  if (score < NEGATIVE_THRESHOLD) return "🔴";
  return "⚪";
}

/** The word for a sentiment score's band. */
export function sentimentLabel(score: number): string {
  if (score > POSITIVE_THRESHOLD) return "positive";
  if (score < NEGATIVE_THRESHOLD) return "negative";
  return "neutral";
}

/** The signed two-decimal rendering of a sentiment score. */
export function formatScore(score: number): string {
  const fixed = score.toFixed(2);
  return score > 0 ? `+${fixed}` : fixed;
}
