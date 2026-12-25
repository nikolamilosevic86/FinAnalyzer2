/**
 * LTTB (Largest-Triangle-Three-Buckets) downsampling (P2.9, design §4.5.1).
 *
 * Reduces a long series to `target` points while preserving visual shape —
 * the full-fidelity series stays available in tooltips via the raw data.
 * Pure function, no dependencies.
 */
export interface Point {
  [key: string]: unknown;
}

/**
 * Downsample `points` to at most `target` points using the LTTB algorithm.
 *
 * @param points - The full series (any order of keys; `valueKey` selects y).
 * @param target - Maximum number of output points (>= 2).
 * @param valueKey - The numeric y-axis key.
 * @returns The downsampled series; the input unchanged when shorter than
 * the target.
 */
export function lttbDownsample<T extends Point>(
  points: T[],
  target: number,
  valueKey: string,
): T[] {
  if (target < 2 || points.length <= target) {
    return points;
  }

  const sampled: T[] = [points[0] as T];
  const bucketSize = (points.length - 2) / (target - 2);

  let previousIndex = 0;
  for (let bucket = 1; bucket < target - 1; bucket += 1) {
    const start = Math.floor((bucket - 1) * bucketSize) + 1;
    const end = Math.min(
      Math.floor(bucket * bucketSize) + 1,
      points.length - 1,
    );

    // Average point of the NEXT bucket (the third triangle vertex).
    const nextStart = Math.floor(bucket * bucketSize) + 1;
    const nextEnd = Math.min(
      Math.floor((bucket + 1) * bucketSize) + 1,
      points.length,
    );
    let avgX = 0;
    let avgY = 0;
    let count = 0;
    for (let i = nextStart; i < nextEnd; i += 1) {
      const point = points[i] as T;
      avgX += i;
      avgY = (avgY + Number(point[valueKey] ?? 0)) as number;
      count += 1;
    }
    avgX = count > 0 ? avgX / count : (nextStart + nextEnd) / 2;
    avgY = count > 0 ? (avgY as number) / count : 0;

    // Pick the point in THIS bucket farthest from the line between the
    // previously selected point and the next bucket's average.
    let maxArea = -1;
    let maxIndex = start;
    const prevPoint = points[previousIndex] as T;
    const prevX = previousIndex;
    const prevY = Number(prevPoint[valueKey] ?? 0);
    for (let i = start; i < end; i += 1) {
      const point = points[i] as T;
      const area = Math.abs(
        (prevX - avgX) * (Number(point[valueKey] ?? 0) - prevY) -
          (prevX - i) * (avgY - prevY),
      );
      if (area > maxArea) {
        maxArea = area;
        maxIndex = i;
      }
    }
    sampled.push(points[maxIndex] as T);
    previousIndex = maxIndex;
  }

  sampled.push(points[points.length - 1] as T);
  return sampled;
}
