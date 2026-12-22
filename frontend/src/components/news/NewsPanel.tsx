/**
 * NewsPanel — company news feed + sentiment chart (P4.6, design §4.5).
 *
 * The sentiment chart (line for the daily mean, bars for article count)
 * renders through the shared chart chrome conventions: ARIA label,
 * sr-only data-table fallback, hover tooltip (date/mean/count). Clicking
 * a day filters the news feed below; the filter is clearable. Window
 * selector: 30/90/365 days (the API's bounded values).
 */
import { useState } from "react";
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import { NEWS_WINDOWS, useNews, useSentimentSeries, type NewsWindow } from "../../hooks/useNews";
import { HELP } from "../../content/help";
import { HowToRead } from "../charts/HowToRead";
import { NewsFeedItem } from "./NewsFeedItem";

interface NewsPanelProps {
  ticker: string;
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

  const points = series.data?.points ?? [];
  const items = feed.data?.items ?? [];
  const visibleItems = selectedDay
    ? items.filter((item) => item.published_at.slice(0, 10) === selectedDay)
    : items;

  // Respect the OS reduced-motion preference for chart animations.
  const prefersReducedMotion =
    typeof window !== "undefined" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  return (
    <section aria-label={`News and sentiment for ${ticker}`} className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h3 className="text-medium font-medium">News &amp; sentiment</h3>
          <HowToRead text={HELP.sentimentChart} />
        </div>
        <div role="group" aria-label="Time window" className="flex gap-1">
          {NEWS_WINDOWS.map((days) => (
            <button
              key={days}
              type="button"
              onClick={() => setWindowDays(days)}
              aria-pressed={windowDays === days}
              className={`rounded-small px-2 py-1 text-tiny ${
                windowDays === days
                  ? "bg-primary text-primary-foreground"
                  : "bg-default-100 text-default-600"
              }`}
            >
              {days}d
            </button>
          ))}
        </div>
      </div>

      <div
        role="img"
        aria-label={`Sentiment over time for ${ticker}: daily mean sentiment and article count`}
        className="h-48 rounded-large border-1 border-default-200 bg-content1 p-2"
      >
        {points.length > 0 ? (
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={points} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--heroui-default-200)" />
              <XAxis dataKey="date" tick={{ fontSize: 10 }} />
              <YAxis yAxisId="left" tick={{ fontSize: 10 }} domain={[-1, 1]} />
              <YAxis yAxisId="right" orientation="right" tick={{ fontSize: 10 }} allowDecimals={false} />
              <Tooltip
                formatter={(value) => [String(value)]}
                labelFormatter={(label) => `Date: ${label}`}
              />
              <Bar
                yAxisId="right"
                dataKey="article_count"
                name="article_count"
                fill="var(--heroui-default-300)"
                isAnimationActive={!prefersReducedMotion}
                onClick={(data: { payload?: { date?: string } }) => {
                  const day = data?.payload?.date;
                  if (day) setSelectedDay(day === selectedDay ? null : day);
                }}
                className="cursor-pointer"
              />
              <Line
                yAxisId="left"
                type="monotone"
                dataKey="mean_sentiment"
                name="mean_sentiment"
                stroke="var(--heroui-primary)"
                dot={false}
                isAnimationActive={!prefersReducedMotion}
              />
            </ComposedChart>
          </ResponsiveContainer>
        ) : (
          <p className="flex h-full items-center justify-center text-small text-default-500">
            No sentiment data in this window.
          </p>
        )}
      </div>

      {/* sr-only data-table fallback: the chart is role="img" and opaque
          to assistive tech without it. Rows are clickable for keyboard
          access to the day filter. */}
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
            <tr
              key={point.date}
              data-testid={`day-${point.date}`}
              onClick={() =>
                setSelectedDay(point.date === selectedDay ? null : point.date)
              }
            >
              <td>{point.date}</td>
              <td>{point.mean_sentiment.toFixed(2)}</td>
              <td>{point.article_count}</td>
            </tr>
          ))}
        </tbody>
      </table>

      {selectedDay && (
        <div className="flex items-center gap-2 text-small text-default-600">
          <span>
            Showing news from <strong>{selectedDay}</strong>
          </span>
          <button
            type="button"
            onClick={() => setSelectedDay(null)}
            className="rounded-small bg-default-100 px-2 py-0.5 text-tiny hover:bg-default-200"
          >
            Clear filter
          </button>
        </div>
      )}

      {feed.isLoading ? (
        <p className="py-4 text-small text-default-500">Loading news…</p>
      ) : visibleItems.length === 0 ? (
        <p className="py-4 text-small text-default-500">
          No news found for this company in the selected window. Coverage
          depends on the data sources — smaller names may have little news.
        </p>
      ) : (
        <div className="rounded-large border-1 border-default-200 bg-content1 px-4">
          {visibleItems.map((item) => (
            <NewsFeedItem key={item.news_id} item={item} />
          ))}
        </div>
      )}
    </section>
  );
}
