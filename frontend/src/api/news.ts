/**
 * Typed API response shapes for the sentiment endpoints (P4.5/P4.6).
 *
 * Mirrors the backend's Pydantic response models (app/api/sentiment.py).
 */

/** Document sentiment + aspects for one news item. */
export interface SentimentPayload {
  /** Document sentiment in [−1, +1]. */
  score: number;
  /** pos | neu | neg */
  label: string;
  /** Detected aspects with polarities. */
  aspects: Array<{ aspect: string; polarity: number; relevance: number }>;
  model_name: string;
  model_version: string;
}

/** One scored news item in the company feed. */
export interface NewsFeedItem {
  news_id: string;
  title: string;
  url: string;
  publisher: string | null;
  published_at: string;
  sentiment: SentimentPayload;
}

/** Response envelope of GET /api/v1/company/{ticker}/news. */
export interface NewsFeedResponse {
  ticker: string;
  total: number;
  items: NewsFeedItem[];
}

/** One daily aggregate of the sentiment series. */
export interface SentimentSeriesPoint {
  date: string;
  mean_sentiment: number;
  article_count: number;
}

/** Response envelope of GET /api/v1/company/{ticker}/sentiment-series. */
export interface SentimentSeriesResponse {
  ticker: string;
  points: SentimentSeriesPoint[];
}
