/**
 * NewsFeedItem — one scored news row (P4.6, design §4.5, §6.4).
 *
 * Sentiment is never color-only: every item shows the emoji (🟢/⚪/🔴),
 * the numeric score, and the label word. Aspect chips render from the
 * scored taxonomy; source links carry rel="noopener noreferrer" because
 * they are external and attacker-influenceable (working agreement §2).
 */
import type { NewsFeedItem as NewsFeedItemType } from "../../api/news";
import {
  formatScore,
  sentimentEmoji,
  sentimentLabel,
} from "./sentimentDisplay";

interface NewsFeedItemProps {
  item: NewsFeedItemType;
}

export function NewsFeedItem({ item }: NewsFeedItemProps) {
  const { sentiment } = item;
  return (
    <article
      data-testid={`news-item-${item.news_id}`}
      className="border-b-1 border-default-100 py-3 last:border-b-0"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <a
            href={item.url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-small font-medium text-default-900 hover:underline"
          >
            {item.title}
          </a>
          <p className="mt-0.5 text-tiny text-default-500">
            {item.publisher ?? "Unknown source"} ·{" "}
            {item.published_at.slice(0, 10)}
          </p>
          {sentiment.aspects.length > 0 && (
            <ul className="mt-1 flex flex-wrap gap-1" aria-label="News aspects">
              {sentiment.aspects.map((aspect) => (
                <li
                  key={aspect.aspect}
                  className="rounded-small bg-default-100 px-1.5 py-0.5 text-tiny text-default-600"
                >
                  {aspect.aspect}
                </li>
              ))}
            </ul>
          )}
        </div>
        <div
          className="shrink-0 text-right"
          aria-label={`Sentiment ${sentimentLabel(sentiment.score)} ${formatScore(sentiment.score)}`}
        >
          <span aria-hidden="true">{sentimentEmoji(sentiment.score)}</span>{" "}
          <span className="text-small font-medium tabular-nums">
            {formatScore(sentiment.score)}
          </span>
          <span className="block text-tiny text-default-500">
            {sentimentLabel(sentiment.score)}
          </span>
        </div>
      </div>
    </article>
  );
}
