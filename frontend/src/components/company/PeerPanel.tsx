/**
 * PeerPanel — same-sector peers with composite scores (P5.4, §4.3 §9).
 *
 * An interactive score bar chart for quick scanning plus a mini-table
 * with score/grade/rank; each peer offers "send to compare".
 */
import { Persons, ScalesBalanced } from "@gravity-ui/icons";
import { Button, Skeleton } from "@heroui/react";
import {
  Bar,
  BarChart,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { HELP } from "../../content/help";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import { usePeers } from "../../hooks/useCompany";
import { ChartTooltip } from "../charts/ChartTooltip";
import {
  AXIS_PROPS,
  GRADE_COLOR,
  prefersReducedMotion,
} from "../charts/chartTheme";
import { ScoreBadge } from "../dashboard/ScoreBadge";
import { TickerAvatar } from "../dashboard/RankingTable";
import { EmptyState } from "../ui/EmptyState";
import { SectionCard } from "../ui/SectionCard";

interface PeerPanelProps {
  ticker: string;
  /** Open Compare with these tickers; without it the Compare buttons are hidden. */
  onCompare?: ((tickers: string[]) => void) | undefined;
}

export function PeerPanel({ ticker, onCompare }: PeerPanelProps) {
  const query = usePeers(ticker);

  if (query.isError) {
    return (
      <PanelErrorCard
        message="Could not load peers."
        correlationId=""
        onRetry={() => void query.refetch()}
      />
    );
  }

  const data = query.data;

  return (
    <section aria-label="Sector peers">
      <SectionCard
        title="Sector peers"
        as="h3"
        icon={<Persons className="size-4.5" />}
        description={
          data?.sector
            ? `Other ${data.sector} companies in the latest run`
            : undefined
        }
        help={HELP.peers}
      >
        {query.isLoading ? (
          <Skeleton className="h-40 w-full rounded-2xl" />
        ) : !data || !data.peers?.length ? (
          <EmptyState height={140} icon={<Persons className="size-5" />}>
            No same-sector peers scored in the latest run yet.
          </EmptyState>
        ) : (
          <div className="grid gap-6 lg:grid-cols-5">
            <div className="lg:col-span-2" aria-hidden="true">
              <ResponsiveContainer
                width="100%"
                height={Math.max(140, data.peers.length * 34)}
              >
                <BarChart
                  data={data.peers}
                  layout="vertical"
                  margin={{ top: 0, right: 8, left: 0, bottom: 0 }}
                >
                  <XAxis type="number" domain={[0, 100]} hide />
                  <YAxis
                    type="category"
                    dataKey="ticker"
                    {...AXIS_PROPS}
                    width={56}
                  />
                  <Tooltip
                    cursor={{ fill: "var(--surface-secondary)", radius: 6 }}
                    content={
                      <ChartTooltip
                        valueFormatter={(v) =>
                          typeof v === "number" ? v.toFixed(1) : String(v)
                        }
                      />
                    }
                  />
                  <Bar
                    dataKey="score"
                    name="Score"
                    radius={[4, 8, 8, 4]}
                    barSize={16}
                    isAnimationActive={!prefersReducedMotion()}
                    background={{ fill: "var(--surface-secondary)", radius: 8 }}
                  >
                    {data.peers.map((p) => (
                      <Cell
                        key={p.ticker}
                        fill={GRADE_COLOR[p.grade] ?? "var(--accent)"}
                      />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="overflow-x-auto lg:col-span-3">
              <table className="fa-table">
                <caption className="sr-only">
                  Same-sector peers with their latest composite scores.{" "}
                  {HELP.peers}
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Ticker</th>
                    <th scope="col">Name</th>
                    <th scope="col">Score</th>
                    <th scope="col">Rank</th>
                    <th scope="col">
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {data.peers.map((peer) => (
                    <tr key={peer.ticker} className="fa-row-hover">
                      <td>
                        <div className="flex items-center gap-2">
                          <TickerAvatar ticker={peer.ticker} />
                          <span className="font-semibold">{peer.ticker}</span>
                        </div>
                      </td>
                      <td className="max-w-[12rem] truncate">{peer.name}</td>
                      <td>
                        <ScoreBadge score={peer.score} grade={peer.grade} />
                      </td>
                      <td className="num text-muted">#{peer.rank}</td>
                      <td className="text-right">
                        {onCompare && (
                          <Button
                            size="sm"
                            variant="tertiary"
                            aria-label={`send ${peer.ticker} to compare`}
                            onPress={() => onCompare([ticker, peer.ticker])}
                          >
                            <ScalesBalanced className="size-3.5" />
                            Compare
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </SectionCard>
    </section>
  );
}
