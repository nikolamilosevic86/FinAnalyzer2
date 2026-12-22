/**
 * Visually-hidden data table fallback for charts (P2.9, design §4.5.1).
 *
 * Screen-reader and no-JS access to the exact points a chart renders —
 * charts are `role="img"` and therefore opaque to assistive tech without
 * this table.
 */
export interface FallbackPoint {
  [key: string]: unknown;
}

interface DataTableFallbackProps {
  caption: string;
  points: FallbackPoint[];
  xKey: string;
  yKey: string;
  xLabel?: string;
  yLabel?: string;
}

/**
 * Render the chart's underlying data as a visually-hidden (`sr-only`)
 * table. Always rendered alongside the chart, never conditionally.
 */
export function DataTableFallback({
  caption,
  points,
  xKey,
  yKey,
  xLabel = "Date",
  yLabel = "Value",
}: DataTableFallbackProps) {
  return (
    <table className="sr-only">
      <caption>{caption}</caption>
      <thead>
        <tr>
          <th scope="col">{xLabel}</th>
          <th scope="col">{yLabel}</th>
        </tr>
      </thead>
      <tbody>
        {points.map((point, index) => (
          <tr key={`${String(point[xKey])}-${index}`}>
            <td>{String(point[xKey])}</td>
            <td>{String(point[yKey])}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
