/**
 * DashboardInsights — KPI tiles and interactive charts summarising the
 * ranked rows currently on screen (score histogram, grade mix donut,
 * sector averages).
 *
 * Only "Companies scored" is a universe figure (the API total); every
 * other tile and chart is computed over the current page and labeled as
 * such. Each chart is a labelled `role="img"` with an sr-only data table.
 */
import {
  ArrowUp,
  ChartColumn,
  ChartPie,
  CircleCheck,
  Layers,
} from "@gravity-ui/icons";
import { Card } from "@heroui/react";
import { useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { isScoredRow, type RankingRow } from "../../api/types";
import { ChartTooltip } from "../charts/ChartTooltip";
import { DataTableFallback } from "../charts/DataTableFallback";
import {
  AXIS_PROPS,
  GRADE_COLOR,
  prefersReducedMotion,
} from "../charts/chartTheme";
import { formatPercent } from "../../lib/format";
import { StatTile } from "../ui/StatTile";

interface DashboardInsightsProps {
  rows: RankingRow[];
  total: number;
}

const BUCKETS = [0, 10, 20, 30, 40, 50, 60, 70, 80, 90];

function bucketColor(start: number): string {
  if (start >= 80) return GRADE_COLOR.A;
  if (start >= 65) return GRADE_COLOR.B;
  if (start >= 50) return GRADE_COLOR.C;
  if (start >= 35) return GRADE_COLOR.D;
  return GRADE_COLOR.E;
}

/**
 * KPI tiles and charts for the ranked rows on the current page.
 *
 * Rows that are not scored yet are ignored (they have no score to chart).
 *
 * Args (props):
 *   rows: Rows on the current page (page-scoped figures).
 *   total: Companies scored in the whole run (universe figure).
 */
export function DashboardInsights({
  rows: allRows,
  total,
}: DashboardInsightsProps) {
  const rows = useMemo(() => allRows.filter(isScoredRow), [allRows]);
  const animate = !prefersReducedMotion();
  const [activeGrade, setActiveGrade] = useState<number | null>(null);

  const stats = useMemo(() => {
    const scores = rows.map((r) => r.score);
    const avg = scores.length
      ? scores.reduce((a, b) => a + b, 0) / scores.length
      : 0;
    const strong = rows.filter(
      (r) => r.grade === "A" || r.grade === "B",
    ).length;
    const rising = rows.filter((r) => (r.rankChange ?? 0) > 0).length;
    const complete = rows.filter(
      (r) => Object.keys(r.pillars ?? {}).length >= 6,
    ).length;

    const histogram = BUCKETS.map((start) => ({
      range: `${start}–${start + 10}`,
      start,
      count: rows.filter(
        (r) =>
          r.score >= start &&
          (start === 90 ? r.score <= 100 : r.score < start + 10),
      ).length,
    }));

    const gradeMap = new Map<string, number>();
    for (const r of rows)
      gradeMap.set(r.grade, (gradeMap.get(r.grade) ?? 0) + 1);
    const grades = ["A", "B", "C", "D", "E"]
      .filter((g) => gradeMap.has(g))
      .map((g) => ({
        grade: `Grade ${g}`,
        key: g,
        count: gradeMap.get(g) ?? 0,
      }));

    const sectorMap = new Map<string, { sum: number; n: number }>();
    for (const r of rows) {
      const key = r.sector ?? "Unclassified";
      const cur = sectorMap.get(key) ?? { sum: 0, n: 0 };
      sectorMap.set(key, { sum: cur.sum + r.score, n: cur.n + 1 });
    }
    const sectors = Array.from(sectorMap.entries())
      .map(([sector, { sum, n }]) => ({
        sector,
        avg: Math.round((sum / n) * 10) / 10,
        n,
      }))
      .sort((a, b) => b.avg - a.avg)
      .slice(0, 7);

    return { avg, strong, rising, complete, histogram, grades, sectors };
  }, [rows]);

  if (rows.length === 0) return null;
  const pct = (n: number) => formatPercent(n / rows.length);
  const onPage = `the ${rows.length} companies on this page`;

  return (
    <div className="flex flex-col gap-4">
      <p className="text-muted text-xs">
        Except for the companies-scored total, figures below are based on{" "}
        {onPage}.
      </p>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatTile
          label="Companies scored"
          value={total.toLocaleString("en-US")}
          hint={`${rows.length} on this page`}
          icon={<Layers className="size-4" />}
        />
        <StatTile
          label="Average score"
          value={stats.avg.toFixed(1)}
          hint="Composite, 0–100 · this page"
          icon={<ChartColumn className="size-4" />}
          tone="default"
        >
          <div className="bg-surface-tertiary h-1.5 overflow-hidden rounded-full">
            <div
              className="from-accent to-success h-full rounded-full bg-gradient-to-r"
              style={{ width: `${stats.avg}%` }}
            />
          </div>
        </StatTile>
        <StatTile
          label="Grade A–B"
          value={pct(stats.strong)}
          hint={`${stats.strong} of ${rows.length} on this page`}
          icon={<CircleCheck className="size-4" />}
          tone="success"
        />
        <StatTile
          label="Climbing"
          value={stats.rising}
          hint="Improved rank vs last run · this page"
          icon={<ArrowUp className="size-4" />}
          tone="warning"
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-12">
        <Card className="border-border/60 gap-3 border p-5 lg:col-span-5">
          <div>
            <h2 className="text-sm font-semibold">Score distribution</h2>
            <p className="text-muted text-xs">
              How the composite scores on this page are spread
            </p>
          </div>
          <div
            role="img"
            aria-label={`Score distribution: histogram of composite scores in 10-point buckets for ${onPage}`}
          >
            <ResponsiveContainer width="100%" height={180}>
              <BarChart
                data={stats.histogram}
                margin={{ top: 4, right: 0, left: -28, bottom: 0 }}
              >
                <XAxis dataKey="start" {...AXIS_PROPS} interval={0} />
                <YAxis {...AXIS_PROPS} allowDecimals={false} />
                <Tooltip
                  cursor={{ fill: "var(--surface-secondary)", radius: 6 }}
                  content={
                    <ChartTooltip
                      labelFormatter={(_l, p) =>
                        `Score ${String(p[0]?.payload?.range ?? "")}`
                      }
                      valueFormatter={(v) => `${String(v)} companies`}
                    />
                  }
                />
                <Bar
                  dataKey="count"
                  name="Companies"
                  radius={[6, 6, 2, 2]}
                  isAnimationActive={animate}
                >
                  {stats.histogram.map((b) => (
                    <Cell key={b.start} fill={bucketColor(b.start)} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
          <DataTableFallback
            caption="Score distribution (companies on this page)"
            points={stats.histogram}
            xKey="range"
            yKey="count"
            xLabel="Score range"
            yLabel="Companies"
          />
        </Card>

        <Card className="border-border/60 gap-3 border p-5 lg:col-span-3">
          <div className="flex items-start justify-between">
            <div>
              <h2 className="text-sm font-semibold">Grade mix</h2>
              <p className="text-muted text-xs">
                Share of each letter grade on this page
              </p>
            </div>
            <ChartPie className="text-muted size-4" />
          </div>
          <div
            className="relative"
            role="img"
            aria-label={`Grade mix: share of each letter grade among ${onPage}`}
          >
            <ResponsiveContainer width="100%" height={150}>
              <PieChart>
                <Pie
                  data={stats.grades}
                  dataKey="count"
                  nameKey="grade"
                  innerRadius={46}
                  outerRadius={68}
                  paddingAngle={3}
                  cornerRadius={6}
                  stroke="none"
                  isAnimationActive={animate}
                  onMouseEnter={(_, i) => setActiveGrade(i)}
                  onMouseLeave={() => setActiveGrade(null)}
                >
                  {stats.grades.map((g, i) => (
                    <Cell
                      key={g.key}
                      fill={GRADE_COLOR[g.key] ?? "var(--muted)"}
                      opacity={
                        activeGrade === null || activeGrade === i ? 1 : 0.35
                      }
                    />
                  ))}
                </Pie>
                <Tooltip
                  content={
                    <ChartTooltip
                      valueFormatter={(v) => `${String(v)} companies`}
                    />
                  }
                />
              </PieChart>
            </ResponsiveContainer>
            <div className="pointer-events-none absolute inset-0 grid place-items-center">
              <div className="text-center">
                <div className="num text-lg font-semibold">
                  {activeGrade !== null && stats.grades[activeGrade]
                    ? pct(stats.grades[activeGrade].count)
                    : rows.length}
                </div>
                <div className="text-muted text-[10px] uppercase">
                  {activeGrade !== null && stats.grades[activeGrade]
                    ? stats.grades[activeGrade].grade
                    : "names"}
                </div>
              </div>
            </div>
          </div>
          <div
            className="flex flex-wrap justify-center gap-x-3 gap-y-1 text-xs"
            aria-hidden="true"
          >
            {stats.grades.map((g) => (
              <span key={g.key} className="text-muted flex items-center gap-1">
                <span
                  className="size-2 rounded-full"
                  style={{ background: GRADE_COLOR[g.key] }}
                />
                {g.key} · {g.count}
              </span>
            ))}
          </div>
          <DataTableFallback
            caption="Grade mix (companies on this page)"
            points={stats.grades}
            xKey="grade"
            yKey="count"
            xLabel="Grade"
            yLabel="Companies"
          />
        </Card>

        <Card className="border-border/60 gap-3 border p-5 lg:col-span-4">
          <div>
            <h2 className="text-sm font-semibold">Average score by sector</h2>
            <p className="text-muted text-xs">Top sectors on this page</p>
          </div>
          <div
            role="img"
            aria-label={`Average score by sector: mean composite score per sector for ${onPage}`}
          >
            <ResponsiveContainer
              width="100%"
              height={Math.max(120, stats.sectors.length * 28)}
            >
              <BarChart
                data={stats.sectors}
                layout="vertical"
                margin={{ top: 0, right: 8, left: 0, bottom: 0 }}
              >
                <defs>
                  <linearGradient id="sectorBar" x1="0" y1="0" x2="1" y2="0">
                    <stop
                      offset="0%"
                      stopColor="var(--accent)"
                      stopOpacity={0.55}
                    />
                    <stop offset="100%" stopColor="var(--accent)" />
                  </linearGradient>
                </defs>
                <XAxis type="number" domain={[0, 100]} hide />
                <YAxis
                  type="category"
                  dataKey="sector"
                  {...AXIS_PROPS}
                  width={110}
                  tickFormatter={(s: string) =>
                    s.length > 16 ? `${s.slice(0, 15)}…` : s
                  }
                />
                <Tooltip
                  cursor={{ fill: "var(--surface-secondary)", radius: 6 }}
                  content={
                    <ChartTooltip
                      valueFormatter={(v, e) =>
                        `${String(v)} avg · ${String(e.payload?.n ?? "")} names`
                      }
                    />
                  }
                />
                <Bar
                  dataKey="avg"
                  name="Avg score"
                  fill="url(#sectorBar)"
                  radius={[4, 6, 6, 4]}
                  barSize={14}
                  isAnimationActive={animate}
                  background={{ fill: "var(--surface-secondary)", radius: 6 }}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <DataTableFallback
            caption="Average score by sector (companies on this page)"
            points={stats.sectors}
            xKey="sector"
            yKey="avg"
            xLabel="Sector"
            yLabel="Average score"
          />
        </Card>
      </div>
    </div>
  );
}
