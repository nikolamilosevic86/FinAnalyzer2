/**
 * PillarRadar — normalized radar/spider chart of the six pillars for
 * shape-of-quality comparison (P6.6, design §4.6). One polygon per
 * ticker; the legend lists tickers by name (never color-only). Hovering
 * a legend entry highlights that ticker's polygon.
 */
import { useState } from "react";
import {
  Legend,
  PolarAngleAxis,
  PolarGrid,
  PolarRadiusAxis,
  Radar,
  RadarChart,
  ResponsiveContainer,
  Tooltip,
} from "recharts";
import { HELP } from "../../content/help";
import { PILLAR_KEYS } from "../../api/types";
import type { CompareRow } from "../../api/company";
import { ChartTooltip } from "../charts/ChartTooltip";
import { SERIES_COLORS } from "../charts/chartTheme";
import { SectionCard } from "../ui/SectionCard";

interface PillarRadarProps {
  rows: CompareRow[];
}

/** Display labels for the pillar keys. */
const PILLAR_LABELS: Record<string, string> = {
  ml: "ML",
  value: "Value",
  quality: "Quality",
  graham: "Graham",
  sentiment: "Sentiment",
  analysts: "Analysts",
};

/** The six-pillar radar chart. */
export function PillarRadar({ rows }: PillarRadarProps) {
  const [focus, setFocus] = useState<string | null>(null);
  // One data point per pillar axis; each ticker contributes its value.
  const data = PILLAR_KEYS.map((pillar) => {
    const point: Record<string, string | number> = {
      pillar: PILLAR_LABELS[pillar] ?? pillar,
    };
    for (const row of rows) {
      const value = row.pillars[pillar];
      if (value !== undefined) {
        point[row.ticker] = value;
      }
    }
    return point;
  });

  return (
    <section aria-label="Pillar radar" className="h-full">
      <SectionCard
        title="Pillar shape"
        as="h3"
        help={HELP.pillarRadar}
        description="Hover a ticker in the legend to highlight it"
        className="h-full"
      >
        <div
          data-testid="pillar-radar"
          role="img"
          aria-label={`Pillar scores (0–100) for ${rows.map((r) => r.ticker).join(", ")}`}
        >
          <ResponsiveContainer width="100%" height={340}>
            <RadarChart data={data} outerRadius="72%">
              <PolarGrid stroke="var(--chart-grid)" />
              <PolarAngleAxis
                dataKey="pillar"
                tick={{
                  fill: "var(--foreground)",
                  fontSize: 12,
                  fontWeight: 500,
                }}
              />
              <PolarRadiusAxis
                domain={[0, 100]}
                tick={{ fill: "var(--muted)", fontSize: 9 }}
                axisLine={false}
                tickCount={5}
              />
              {rows.map((row, index) => {
                const color =
                  SERIES_COLORS[index % SERIES_COLORS.length] ??
                  "var(--accent)";
                const dim = focus !== null && focus !== row.ticker;
                return (
                  <Radar
                    key={row.ticker}
                    name={row.ticker}
                    dataKey={row.ticker}
                    stroke={color}
                    strokeWidth={focus === row.ticker ? 3 : 2}
                    strokeOpacity={dim ? 0.25 : 1}
                    fill={color}
                    fillOpacity={dim ? 0.03 : focus === row.ticker ? 0.3 : 0.14}
                    dot={{ r: 3, fillOpacity: dim ? 0.2 : 1 }}
                    isAnimationActive={false}
                  />
                );
              })}
              <Tooltip
                content={
                  <ChartTooltip
                    valueFormatter={(v) =>
                      typeof v === "number" ? v.toFixed(0) : String(v)
                    }
                  />
                }
              />
              <Legend
                iconType="circle"
                wrapperStyle={{ paddingTop: 8, cursor: "pointer" }}
                onMouseEnter={(entry: { value?: unknown }) =>
                  setFocus(String(entry.value ?? ""))
                }
                onMouseLeave={() => setFocus(null)}
              />
            </RadarChart>
          </ResponsiveContainer>
        </div>
        <table className="sr-only">
          <caption>Pillar scores by company (0–100)</caption>
          <thead>
            <tr>
              <th scope="col">Pillar</th>
              {rows.map((row) => (
                <th key={row.ticker} scope="col">
                  {row.ticker}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {PILLAR_KEYS.map((pillar) => (
              <tr key={pillar}>
                <th scope="row">{PILLAR_LABELS[pillar] ?? pillar}</th>
                {rows.map((row) => {
                  const value = row.pillars[pillar];
                  return (
                    <td key={row.ticker}>
                      {value === undefined ? "N/A" : value.toFixed(0)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </SectionCard>
    </section>
  );
}
