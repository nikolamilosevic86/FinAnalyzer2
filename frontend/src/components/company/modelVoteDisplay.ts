/**
 * Model-vote display helpers (P5.5, design principle 2).
 *
 * Kept out of the component file so react-refresh can hot-reload the
 * component cleanly (same pattern as sentimentDisplay.ts).
 */

/** Disagreement band (design principle 2): |ΔP| above this is flagged. */
export const DISAGREEMENT_THRESHOLD = 0.2;

/**
 * Whether any two model probabilities differ by more than the threshold.
 */
export function hasDisagreement(
  votes: Array<{ probability: number | null }>,
): boolean {
  const probabilities = votes
    .map((vote) => vote.probability)
    .filter((probability): probability is number => probability !== null);
  if (probabilities.length < 2) {
    return false;
  }
  return (
    Math.max(...probabilities) - Math.min(...probabilities) >
    DISAGREEMENT_THRESHOLD
  );
}

/** The BUY/HOLD/AVOID label for a probability (design §6.1 bands). */
export function labelForProbability(probability: number): string {
  if (probability >= 0.6) return "BUY";
  if (probability >= 0.4) return "HOLD";
  return "AVOID";
}
