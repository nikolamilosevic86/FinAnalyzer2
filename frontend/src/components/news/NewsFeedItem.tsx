/**
 * NewsFeedItem — one scored news row (P4.6, design §4.5, §6.4).
 *
 * Sentiment is never color-only: every item shows the emoji (🟢/⚪/🔴),
 * the numeric score, and the label word. Aspect chips render from the
 * scored taxonomy; source links carry rel="noopener noreferrer" because
 * they are external and attacker-influenceable (working agreement §2).
 */
import { ArrowUpRightFromSquare } from "@gravity-ui/icons";
import type { NewsFeedItem as NewsFeedItemType } from "../../api/news";
import {
  formatScore,
  sentimentEmoji,
  sentimentLabel,
} from "./sentimentDisplay";

interface NewsFeedItemProps {
  item: NewsFeedItemType;
}

const LABEL_TONE: Record<string, string> = {
  positive: "bg-success-soft text-success-soft-foreground",
  negative: "bg-danger-soft text-danger-soft-foreground",
  neutral: "bg-default text-muted",
};

const LABEL_BAR: Record<string, string> = {
  positive: "bg-success",
  negative: "bg-danger",
  neutral: "bg-border",
};

export function NewsFeedItem({ item }: NewsFeedItemProps) {
  const { sentiment } = item;
  const label = sentimentLabel(sentiment.score);
  return (
    <article
      data-testid={`news-item-${item.news_id}`}
      className="group hover:bg-surface-secondary/60 relative flex items-start gap-3 rounded-xl px-3 py-3 transition-colors"
    >
      <span
        className={`mt-1 h-10 w-1 shrink-0 rounded-full ${LABEL_BAR[label]}`}
        aria-hidden="true"
      />
      <div className="min-w-0 flex-1">
        <a
          href={item.url}
          target="_blank"
          rel="noopener noreferrer"
          className="group-hover:text-accent inline-flex items-start gap-1.5 text-sm font-medium leading-snug transition-colors"
        >
          {item.title}
          <ArrowUpRightFromSquare
            className="mt-0.5 size-3 shrink-0 opacity-0 transition-opacity group-hover:opacity-60"
            aria-hidden="true"
          />
        </a>
        <p className="text-muted mt-1 text-xs">
          {item.publisher ?? "Unknown source"} ·{" "}
          {item.published_at.slice(0, 10)}
        </p>
        {sentiment.aspects.length > 0 && (
          <ul className="mt-2 flex flex-wrap gap-1" aria-label="News aspects">
            {sentiment.aspects.map((aspect) => (
              <li
                key={aspect.aspect}
                className="bg-surface-tertiary text-muted rounded-md px-1.5 py-0.5 text-[11px] font-medium"
              >
                {aspect.aspect}
              </li>
            ))}
          </ul>
        )}
      </div>
      <div
        className={`flex shrink-0 flex-col items-end rounded-xl px-2.5 py-1.5 ${LABEL_TONE[label]}`}
        aria-label={`Sentiment ${label} ${formatScore(sentiment.score)}`}
      >
        <span className="flex items-center gap-1">
          <span aria-hidden="true" className="text-[10px]">
            {sentimentEmoji(sentiment.score)}
          </span>
          <span className="num text-sm font-semibold">
            {formatScore(sentiment.score)}
          </span>
        </span>
        <span className="text-[10px] font-medium uppercase tracking-wide">
          {label}
        </span>
      </div>
    </article>
  );
}
