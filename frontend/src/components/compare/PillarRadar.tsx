/**
 * PillarRadar — normalized radar/spider chart of the six pillars for
 * shape-of-quality comparison (P6.6, design §4.6). One polygon per
 * ticker; the legend lists tickers by name (never color-only).
 */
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
import { HowToRead } from "../charts/HowToRead";
import { PILLAR_KEYS } from "../../api/types";
import type { CompareRow } from "../../api/company";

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
    <section
      aria-label="Pillar radar"
      className="rounded-large border-1 border-default-200 bg-content1 p-4 shadow-small"
    >
      <header className="mb-2 flex items-center justify-between gap-2">
        <h3 className="text-medium font-medium">Pillar shape</h3>
        <HowToRead text={HELP.pillarRadar} />
      </header>
      <div data-testid="pillar-radar">
        <ResponsiveContainer width="100%" height={280}>
          <RadarChart data={data} outerRadius="72%">
            <PolarGrid />
            <PolarAngleAxis dataKey="pillar" tick={{ fontSize: 11 }} />
            <PolarRadiusAxis domain={[0, 100]} tick={{ fontSize: 10 }} />
            {rows.map((row) => (
              <Radar
                key={row.ticker}
                name={row.ticker}
                dataKey={row.ticker}
                stroke="var(--heroui-primary)"
                fill="var(--heroui-primary)"
                fillOpacity={0.15}
                isAnimationActive={false}
              />
            ))}
            <Tooltip />
            <Legend />
          </RadarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}
