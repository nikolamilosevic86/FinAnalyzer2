/**
 * Simple moving average over a price series (P5.4 price chart overlays).
 *
 * Pure function: returns one value per input position; the first
 * ``window − 1`` positions are ``null`` (the window is not yet full —
 * a partial-window average would understate the level, §4.3).
 */

/**
 * Compute the SMA of ``values`` over ``window`` observations.
 *
 * @param values - The series, oldest first.
 * @param window - The averaging window (e.g. 50, 200).
 * @returns One entry per input; ``null`` until ``window`` observations
 * have accumulated.
 */
export function smaSeries(
  values: number[],
  window: number,
): Array<number | null> {
  if (window < 1) {
    throw new Error("sma window must be >= 1");
  }
  return values.map((_, index) => {
    if (index + 1 < window) {
      return null;
    }
    const slice = values.slice(index + 1 - window, index + 1);
    return slice.reduce((sum, value) => sum + value, 0) / window;
  });
}
