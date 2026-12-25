/**
 * Watchlist persistence (P5.6, F12).
 *
 * v1 decision: no auth, single user — the watchlist lives in
 * localStorage (no backend table). Revisit if multi-user ever lands.
 * Pure functions over a sorted, deduplicated ticker list.
 */

const STORAGE_KEY = "finanalyzer2.watchlist";

/** Read the watchlist tickers (empty when nothing is stored). */
export function loadWatchlist(): string[] {
  if (typeof window === "undefined") {
    return [];
  }
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) {
      return [];
    }
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      return [];
    }
    return [
      ...new Set(
        parsed.filter((item): item is string => typeof item === "string"),
      ),
    ].sort();
  } catch {
    return [];
  }
}

/** Persist the watchlist tickers (deduplicated, sorted). */
export function saveWatchlist(tickers: string[]): string[] {
  const next = [...new Set(tickers)].sort();
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    } catch {
      // Storage unavailable (private mode / quota): keep the in-memory list.
    }
  }
  return next;
}

/** Add one ticker; returns the updated list. */
export function addToWatchlist(ticker: string): string[] {
  return saveWatchlist([...loadWatchlist(), ticker.toUpperCase()]);
}

/** Remove one ticker; returns the updated list. */
export function removeFromWatchlist(ticker: string): string[] {
  return saveWatchlist(
    loadWatchlist().filter((item) => item !== ticker.toUpperCase()),
  );
}

/** Whether the ticker is on the watchlist. */
export function isOnWatchlist(ticker: string): boolean {
  return loadWatchlist().includes(ticker.toUpperCase());
}
