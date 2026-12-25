/**
 * NewsPanel — company news feed + sentiment chart (P4.6, design §4.5).
 *
 * The sentiment chart (area for the daily mean, bars for article count)
 * renders through the shared chart chrome conventions: ARIA label,
 * sr-only data-table fallback, hover tooltip (date/mean/count). Clicking
 * a day filters the news feed below; the filter is clearable. Window
 * selector: 30/90/365 days (the API's bounded values).
 */
import { Funnel, Xmark } from "@gravity-ui/icons";
import { Button, Chip, ScrollShadow, Skeleton } from "@heroui/react";
import { useMemo, useState } from "react";
import {
  Area,
  Bar,
  CartesianGrid,
  Cell,
  ComposedChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import {
  NEWS_WINDOWS,
  useNews,
  useSentimentSeries,
  type NewsWindow,
} from "../../hooks/useNews";
import { HELP } from "../../content/help";
import { ChartTooltip } from "../charts/ChartTooltip";
import {
  AXIS_PROPS,
  GRID_PROPS,
  prefersReducedMotion,
} from "../charts/chartTheme";
import { EmptyState } from "../ui/EmptyState";
import { SectionCard } from "../ui/SectionCard";
import { Segmented } from "../ui/Segmented";
import { NewsFeedItem } from "./NewsFeedItem";
import { formatScore } from "./sentimentDisplay";
import { formatIsoDate } from "../../lib/format";

interface NewsPanelProps {
  ticker: string;
}

function NewspaperIcon() {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      className="size-4.5"
      aria-hidden="true"
    >
      <rect
        x="1.75"
        y="2.75"
        width="10.5"
        height="10.5"
        rx="1.5"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="M12.25 5.5h1a1 1 0 0 1 1 1v5.25a1.5 1.5 0 0 1-1.5 1.5h-1.5"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="M4.5 5.75h4.5M4.5 8h4.5M4.5 10.25h3"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </svg>
  );
}

/**
 * The company news panel: sentiment chart on top, feed below, day-filter
 * wiring between them (§4.5.1 chart-driven filtering).
 */
export function NewsPanel({ ticker }: NewsPanelProps) {
  const [windowDays, setWindowDays] = useState<NewsWindow>(30);
  const [selectedDay, setSelectedDay] = useState<string | null>(null);

  const series = useSentimentSeries(ticker, windowDays);
  const feed = useNews(ticker, windowDays);

  const points = useMemo(() => series.data?.points ?? [], [series.data]);
  const summary = useMemo(() => {
    const articles = points.reduce((sum, p) => sum + p.article_count, 0);
    const weighted = articles
      ? points.reduce((sum, p) => sum + p.mean_sentiment * p.article_count, 0) /
        articles
      : null;
    return { articles, weighted };
  }, [points]);

  if (series.isError || feed.isError) {
    return (
      <PanelErrorCard
        message="Could not load news for this company."
        correlationId=""
        onRetry={() => {
          void series.refetch();
          void feed.refetch();
        }}
      />
    );
  }

  const items = feed.data?.items ?? [];
  const visibleItems = selectedDay
    ? items.filter((item) => item.published_at.slice(0, 10) === selectedDay)
    : items;

  // Respect the OS reduced-motion preference for chart animations.
  const animate = !prefersReducedMotion();
  const toggleDay = (day: string) =>
    setSelectedDay(day === selectedDay ? null : day);

  return (
    <section aria-label={`News and sentiment for ${ticker}`}>
      <SectionCard
        title={<>News &amp; sentiment</>}
        as="h3"
        icon={<NewspaperIcon />}
        help={HELP.sentimentChart}
        description="Daily FinBERT sentiment and article volume — click a bar to filter the feed."
        actions={
          <Segmented
            aria-label="Time window"
            value={String(windowDays)}
            options={NEWS_WINDOWS.map((days) => ({
              value: String(days),
              label: `${days}d`,
            }))}
            onChange={(value) => {
              setWindowDays(Number(value) as NewsWindow);
              setSelectedDay(null);
            }}
          />
        }
      >
        <div className="grid gap-6 lg:grid-cols-5">
          <div className="flex flex-col gap-3 lg:col-span-3">
            {summary.weighted !== null && (
              <div className="flex flex-wrap gap-2 text-xs">
                <Chip
                  size="sm"
                  variant="soft"
                  color={
                    summary.weighted > 0.15
                      ? "success"
                      : summary.weighted < -0.15
                        ? "danger"
                        : "default"
                  }
                >
                  <span className="num">
                    avg {formatScore(summary.weighted)}
                  </span>
                </Chip>
                <Chip size="sm" variant="soft">
                  <span className="num">{summary.articles} articles</span>
                </Chip>
              </div>
            )}
            <div
              role="img"
              aria-label={`Sentiment over time for ${ticker}: daily mean sentiment and article count`}
              className="h-60"
            >
              {points.length > 0 ? (
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart
                    data={points}
                    margin={{ top: 8, right: 0, bottom: 0, left: -8 }}
                  >
                    <defs>
                      <linearGradient
                        id={`sent-${ticker}`}
                        x1="0"
                        y1="0"
                        x2="0"
                        y2="1"
                      >
                        <stop
                          offset="0%"
                          stopColor="var(--success)"
                          stopOpacity={0.35}
                        />
                        <stop
                          offset="50%"
                          stopColor="var(--success)"
                          stopOpacity={0.02}
                        />
                        <stop
                          offset="50%"
                          stopColor="var(--danger)"
                          stopOpacity={0.02}
                        />
                        <stop
                          offset="100%"
                          stopColor="var(--danger)"
                          stopOpacity={0.35}
                        />
                      </linearGradient>
                    </defs>
                    <CartesianGrid {...GRID_PROPS} />
                    <XAxis
                      dataKey="date"
                      {...AXIS_PROPS}
                      minTickGap={28}
                      tickFormatter={(d: string) =>
                        formatIsoDate(d, { month: "short", day: "numeric" })
                      }
                    />
                    <YAxis
                      yAxisId="left"
                      {...AXIS_PROPS}
                      width={40}
                      domain={[-1, 1]}
                      ticks={[-1, -0.5, 0, 0.5, 1]}
                    />
                    <YAxis
                      yAxisId="right"
                      orientation="right"
                      {...AXIS_PROPS}
                      width={28}
                      allowDecimals={false}
                    />
                    <ReferenceLine
                      yAxisId="left"
                      y={0}
                      stroke="var(--border)"
                    />
                    <Tooltip
                      cursor={{ fill: "var(--surface-secondary)", radius: 4 }}
                      content={
                        <ChartTooltip
                          labelFormatter={(l) =>
                            formatIsoDate(String(l), { dateStyle: "medium" })
                          }
                          valueFormatter={(v, e) =>
                            typeof v === "number" &&
                            e.dataKey === "mean_sentiment"
                              ? formatScore(v)
                              : String(v)
                          }
                        />
                      }
                    />
                    <Bar
                      yAxisId="right"
                      dataKey="article_count"
                      name="Articles"
                      radius={[4, 4, 0, 0]}
                      maxBarSize={18}
                      isAnimationActive={animate}
                      onClick={(data: { payload?: { date?: string } }) => {
                        const day = data?.payload?.date;
                        if (day) toggleDay(day);
                      }}
                      className="cursor-pointer"
                    >
                      {points.map((p) => (
                        <Cell
                          key={p.date}
                          fill={
                            selectedDay === p.date
                              ? "var(--accent)"
                              : "var(--muted)"
                          }
                          fillOpacity={
                            selectedDay === null || selectedDay === p.date
                              ? 0.35
                              : 0.12
                          }
                        />
                      ))}
                    </Bar>
                    <Area
                      yAxisId="left"
                      type="monotone"
                      dataKey="mean_sentiment"
                      name="Mean sentiment"
                      stroke="var(--accent)"
                      strokeWidth={2}
                      fill={`url(#sent-${ticker})`}
                      baseValue={0}
                      dot={false}
                      activeDot={{
                        r: 4,
                        strokeWidth: 2,
                        stroke: "var(--surface)",
                      }}
                      isAnimationActive={animate}
                    />
                  </ComposedChart>
                </ResponsiveContainer>
              ) : (
                <EmptyState height={240}>
                  No sentiment data in this window.
                </EmptyState>
              )}
            </div>
          </div>

          {/* sr-only data-table fallback: the chart is role="img" and opaque
              to assistive tech without it. Each date is a button, so the day
              filter works from the keyboard. */}
          <table className="sr-only">
            <caption>
              Daily sentiment for {ticker}. {HELP.sentimentChart}
            </caption>
            <thead>
              <tr>
                <th scope="col">Date</th>
                <th scope="col">Mean sentiment</th>
                <th scope="col">Articles</th>
              </tr>
            </thead>
            <tbody>
              {points.map((point) => (
                <tr key={point.date} data-testid={`day-${point.date}`}>
                  <td>
                    <button
                      type="button"
                      aria-pressed={selectedDay === point.date}
                      aria-label={`Show news from ${point.date}`}
                      onClick={() => toggleDay(point.date)}
                    >
                      {point.date}
                    </button>
                  </td>
                  <td>{point.mean_sentiment.toFixed(2)}</td>
                  <td>{point.article_count}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <div className="flex min-w-0 flex-col gap-2 lg:col-span-2">
            <div className="flex min-h-8 items-center justify-between gap-2">
              <span className="text-muted text-xs font-medium tracking-wide uppercase">
                Latest headlines
              </span>
              {selectedDay && (
                <div className="flex items-center gap-1.5 text-xs">
                  <Funnel className="text-accent size-3.5" />
                  <span>
                    Showing news from <strong>{selectedDay}</strong>
                  </span>
                  <Button
                    size="sm"
                    variant="ghost"
                    onPress={() => setSelectedDay(null)}
                    className="h-6 px-2 text-xs"
                  >
                    <Xmark className="size-3" />
                    Clear filter
                  </Button>
                </div>
              )}
            </div>
            {feed.isLoading ? (
              <div className="flex flex-col gap-2">
                {[0, 1, 2].map((i) => (
                  <Skeleton key={i} className="h-16 rounded-xl" />
                ))}
              </div>
            ) : visibleItems.length === 0 ? (
              <EmptyState height={200} icon={<NewspaperIcon />}>
                No news found for this company in the selected window. Coverage
                depends on the data sources — smaller names may have little
                news.
              </EmptyState>
            ) : (
              <ScrollShadow className="-mx-3 max-h-80" hideScrollBar={false}>
                {visibleItems.map((item) => (
                  <NewsFeedItem key={item.news_id} item={item} />
                ))}
              </ScrollShadow>
            )}
          </div>
        </div>
      </SectionCard>
    </section>
  );
}
