/**
 * PriceChart — company price history with SMA overlays + sentiment
 * toggle (P5.4, design §4.3 section 1).
 *
 * Line = adjusted close; SMA50/SMA200 overlays; optional sentiment
 * overlay (daily mean on a secondary axis). Crosshair tooltip shows
 * date/close/SMA/volume. The sr-only table exposes the underlying
 * points; the sentiment toggle is a labeled switch, never color-only.
 */
import { useMemo, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import { useCompanyPrices } from "../../hooks/useCompany";
import { useSentimentSeries } from "../../hooks/useNews";
import { HELP } from "../../content/help";
import { HowToRead } from "../charts/HowToRead";
import { smaSeries } from "../../lib/sma";

interface PriceChartProps {
  ticker: string;
  currency: string;
}

type SeriesRow = {
  date: string;
  close: number;
  sma50: number | null;
  sma200: number | null;
  volume: number;
  sentiment: number | null;
};

/**
 * The price chart panel: SMA overlays, sentiment toggle, sr-only table.
 */
export function PriceChart({ ticker, currency }: PriceChartProps) {
  const [showSentiment, setShowSentiment] = useState(false);
  const prices = useCompanyPrices(ticker, 365);
  const sentiment = useSentimentSeries(ticker, 365);

  const rows = useMemo<SeriesRow[]>(() => {
    const bars = prices.data?.bars ?? [];
    const closes = bars.map((bar) => bar.adj_close);
    const sma50 = smaSeries(closes, 50);
    const sma200 = smaSeries(closes, 200);
    const sentimentByDay = new Map(
      (sentiment.data?.points ?? []).map((point) => [point.date, point.mean_sentiment]),
    );
    return bars.map((bar, index) => ({
      date: bar.date,
      close: bar.adj_close,
      sma50: sma50[index] ?? null,
      sma200: sma200[index] ?? null,
      volume: bar.volume,
      sentiment: sentimentByDay.get(bar.date) ?? null,
    }));
  }, [prices.data, sentiment.data]);

  if (prices.isError) {
    return (
      <PanelErrorCard
        message="Could not load price history for this company."
        correlationId=""
        onRetry={() => void prices.refetch()}
      />
    );
  }

  const asOf = prices.data?.bars.at(-1)?.date ?? null;

  return (
    <section aria-label={`Price history for ${ticker}`} className="space-y-2">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h3 className="text-medium font-medium">Price history</h3>
          {asOf && (
            <span className="rounded-small bg-default-100 px-2 py-0.5 text-tiny text-default-500">
              as of {asOf}
            </span>
          )}
          <HowToRead text={HELP.priceChartCompany} />
        </div>
        <label className="flex items-center gap-2 text-small text-default-600">
          <input
            type="checkbox"
            checked={showSentiment}
            onChange={(event) => setShowSentiment(event.target.checked)}
            aria-label="Show sentiment overlay"
          />
          Sentiment overlay
        </label>
      </header>

      {prices.isLoading ? (
        <div
          data-testid="price-chart-skeleton"
          className="h-64 w-full rounded-medium bg-default-100 motion-safe:animate-pulse"
        />
      ) : rows.length === 0 ? (
        <p className="flex h-64 items-center justify-center text-small text-default-500">
          No price data available yet.
        </p>
      ) : (
        <>
          <div
            role="img"
            aria-label={`Adjusted close price for ${ticker} with 50- and 200-day moving averages${
              showSentiment ? " and daily sentiment overlay" : ""
            }`}
            className="h-64 w-full"
          >
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={rows} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--heroui-default-200)" />
                <XAxis dataKey="date" tick={{ fontSize: 10 }} />
                <YAxis
                  yAxisId="price"
                  tick={{ fontSize: 10 }}
                  domain={["auto", "auto"]}
                  tickFormatter={(value: number) => value.toFixed(0)}
                />
                {showSentiment && (
                  <YAxis
                    yAxisId="sentiment"
                    orientation="right"
                    tick={{ fontSize: 10 }}
                    domain={[-1, 1]}
                  />
                )}
                <Tooltip
                  formatter={(value, name) => [String(value), String(name)]}
                  labelFormatter={(label) => `Date: ${String(label)}`}
                />
                <Line
                  yAxisId="price"
                  type="monotone"
                  dataKey="close"
                  name={`close (${currency})`}
                  stroke="var(--heroui-primary)"
                  dot={false}
                  isAnimationActive={false}
                />
                <Line
                  yAxisId="price"
                  type="monotone"
                  dataKey="sma50"
                  name="SMA50"
                  stroke="var(--heroui-secondary)"
                  dot={false}
                  isAnimationActive={false}
                  connectNulls
                />
                <Line
                  yAxisId="price"
                  type="monotone"
                  dataKey="sma200"
                  name="SMA200"
                  stroke="var(--heroui-warning)"
                  dot={false}
                  isAnimationActive={false}
                  connectNulls
                />
                {showSentiment && (
                  <Line
                    yAxisId="sentiment"
                    type="monotone"
                    dataKey="sentiment"
                    name="sentiment"
                    stroke="var(--heroui-success)"
                    dot={false}
                    isAnimationActive={false}
                    connectNulls
                  />
                )}
              </LineChart>
            </ResponsiveContainer>
          </div>
          <table className="sr-only">
            <caption>Daily prices for {ticker}.</caption>
            <thead>
              <tr>
                <th scope="col">Date</th>
                <th scope="col">Close</th>
                <th scope="col">SMA50</th>
                <th scope="col">SMA200</th>
                <th scope="col">Volume</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.date}>
                  <td>{row.date}</td>
                  <td>{row.close.toFixed(2)}</td>
                  <td>{row.sma50 === null ? "N/A" : row.sma50.toFixed(2)}</td>
                  <td>{row.sma200 === null ? "N/A" : row.sma200.toFixed(2)}</td>
                  <td>{row.volume}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
