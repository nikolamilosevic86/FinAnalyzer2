/**
 * Portfolio candidate list (P6.6, design §4.6 cross-view loop).
 *
 * localStorage-backed (v1 decision: no auth, single user — same
 * rationale as the watchlist). The Portfolio page reads the list to
 * preselect nothing by default but surface candidates; the company
 * page toggles a ticker in/out.
 */

const STORAGE_KEY = "finanalyzer2.portfolio-candidates";

/** Read the candidate tickers (sorted, deduplicated, uppercase). */
export function loadCandidates(): string[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return [
      ...new Set(
        parsed
          .filter((t): t is string => typeof t === "string")
          .map((t) => t.toUpperCase()),
      ),
    ].sort();
  } catch {
    return [];
  }
}

/** Add a ticker; returns the updated list. */
export function addCandidate(ticker: string): string[] {
  const next = [...new Set([...loadCandidates(), ticker.toUpperCase()])].sort();
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  } catch {
    // Storage unavailable (private mode / quota): keep the in-memory list.
  }
  return next;
}

/** Remove a ticker; returns the updated list. */
export function removeCandidate(ticker: string): string[] {
  const next = loadCandidates().filter((t) => t !== ticker.toUpperCase());
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  } catch {
    // Storage unavailable: keep the in-memory list.
  }
  return next;
}

/** Whether the ticker is currently a candidate (case-insensitive). */
export function isCandidate(ticker: string): boolean {
  return loadCandidates().includes(ticker.toUpperCase());
}
