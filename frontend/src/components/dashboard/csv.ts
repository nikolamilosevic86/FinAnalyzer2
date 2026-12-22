/**
 * CSV export for the ranking view (P2.12, F14).
 *
 * Client-side only: emits exactly the filtered, visible columns of the
 * current view. RFC 4180 quoting for names containing commas/quotes.
 */
import type { RankingRow } from "../../api/types";

/**
 * Serialize the given rows to CSV with the given visible columns.
 */
export function exportRankingCsv(
  rows: RankingRow[],
  columns: readonly string[],
): string {
  const header = columns.join(",");
  const body = rows
    .map((row) =>
      columns
        .map((column) => {
          const value = (row as unknown as Record<string, unknown>)[column];
          const text =
            value === null || value === undefined
              ? "N/A"
              : typeof value === "number"
                ? String(value)
                : String(value);
          // RFC 4180: quote when the value contains comma, quote, or newline.
          if (/[",\n]/.test(text)) {
            return `"${text.replace(/"/g, '""')}"`;
          }
          return text;
        })
        .join(","),
    )
    .join("\n");
  return `${header}\n${body}\n`;
}

/**
 * Trigger a browser download of the CSV (client-side, no server round-trip).
 * The anchor is not appended to the DOM — a detached anchor's click()
 * initiates the download in all modern browsers.
 */
export function exportRankingCsvDownload(
  rows: RankingRow[],
  columns: readonly string[],
  filename: string,
): void {
  const blob = new Blob([exportRankingCsv(rows, columns)], {
    type: "text/csv;charset=utf-8",
  });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}
