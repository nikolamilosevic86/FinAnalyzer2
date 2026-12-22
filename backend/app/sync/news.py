"""News sync + dedup pipeline (P1.3, design §5.3 job 4, §6.4).

Dedup happens **before** persistence:

1. **Exact duplicates** — normalized URL or normalized title hash collide.
2. **Near-duplicates** — syndicated copies of the same story cluster when
   the token-Jaccard similarity of the normalized titles exceeds 0.92
   (the design's embedding-cosine rule, §6.4, approximated lexically in
   v1; the embedding model lands with the P4 sentiment worker which needs
   it anyway). Only one representative per cluster is stored.

The sync is incremental: items whose (ticker, hash) already exists are
skipped. US tickers run hourly, EU tickers on a 4-hourly cycle (§5.1.5).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Company, NewsItem
from app.ingestion.base import NoDataError, ProviderError

# Near-duplicate clustering threshold (design §6.4: cosine > 0.92).
_NEAR_DUPLICATE_THRESHOLD = 0.92
# Tracking parameters stripped during URL normalization.
_TRACKING_PARAMS = frozenset(
    {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "ref"}
)


class NewsProvider(Protocol):
    """Provider exposing ``get_news``."""

    name: str

    async def get_news(self, ticker: str) -> list[dict[str, Any]]:
        """Return news items for ``ticker``."""
        ...


@dataclass
class NewsSyncResult:
    """Outcome of one news-sync run."""

    inserted: int = 0
    duplicates_skipped: int = 0
    cycles: dict[str, str] = field(default_factory=dict)


def normalize_url(url: str) -> str:
    """Normalize a news URL: lowercase host, strip tracking params/fragment.

    Args:
        url: The raw URL from the provider.

    Returns:
        The canonical form used for exact-duplicate detection.
    """
    parts = urlsplit(url.strip())
    query = "&".join(
        piece
        for piece in parts.query.split("&")
        if piece and piece.split("=", 1)[0].lower() not in _TRACKING_PARAMS
    )
    return urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            parts.path.lower().rstrip("/"),
            query,
            "",
        )
    )


def title_hash(title: str) -> str:
    """Stable hash of a normalized title (case/punctuation-insensitive).

    Args:
        title: The raw headline.

    Returns:
        A 64-char hex digest of the normalized title.
    """
    import hashlib

    normalized = "".join(ch.lower() for ch in title if ch.isalnum())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _tokens(title: str) -> set[str]:
    """Lowercased word tokens of a title (lexical similarity input).

    Punctuation is stripped per word; pure-symbol tokens are dropped so
    headlines differing only in punctuation still compare equal.
    """
    return {
        word.lower().strip(".,!?;:\"'()[]")
        for word in title.split()
        if any(ch.isalnum() for ch in word)
    }


def _jaccard(a: set[str], b: set[str]) -> float:
    """Jaccard similarity of two token sets (0..1)."""
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


class Deduplicator:
    """Clusters exact and near-duplicate news items before persistence."""

    def __init__(self, threshold: float = _NEAR_DUPLICATE_THRESHOLD) -> None:
        """Create the deduplicator.

        Args:
            threshold: Similarity above which two headlines cluster.
        """
        self._threshold = threshold

    def deduplicate(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Return items with duplicates collapsed to one representative.

        Args:
            items: Provider news items (dicts with at least title/url).

        Returns:
            The deduplicated list, preserving first-seen order.
        """
        kept: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        seen_hashes: set[str] = set()
        kept_tokens: list[set[str]] = []
        for item in items:
            url = normalize_url(str(item.get("url", "")))
            digest = title_hash(str(item.get("title", "")))
            if url in seen_urls or digest in seen_hashes:
                continue
            tokens = _tokens(str(item.get("title", "")))
            if any(_jaccard(tokens, prev) > self._threshold for prev in kept_tokens):
                continue
            seen_urls.add(url)
            seen_hashes.add(digest)
            kept_tokens.append(tokens)
            kept.append(item)
        return kept


async def sync_news(
    session: AsyncSession,
    provider: NewsProvider,
    tickers: list[str],
    *,
    eu_tickers: set[str] | None = None,
) -> NewsSyncResult:
    """Sync news for ``tickers`` with dedup before persistence.

    Args:
        session: Active async database session.
        provider: News provider (usually a ProviderChain).
        tickers: Tickers to sync.
        eu_tickers: Tickers on the 4-hourly EU cycle (default: none).

    Returns:
        A :class:`NewsSyncResult` with insert/skip counts and per-ticker
        cycle labels.
    """
    eu = eu_tickers or set()
    known = set((await session.execute(select(Company.ticker))).scalars().all())
    existing_hashes = set((await session.execute(select(NewsItem.ticker, NewsItem.hash))).all())
    existing_pairs = {(ticker, digest) for ticker, digest in existing_hashes}

    result = NewsSyncResult()
    dedup = Deduplicator()
    for ticker in tickers:
        if ticker not in known:
            continue
        result.cycles[ticker] = "4h" if ticker in eu else "1h"
        try:
            items = await provider.get_news(ticker)
        except (NoDataError, ProviderError):
            continue
        before = len(items)
        deduped = dedup.deduplicate(items)
        result.duplicates_skipped += before - len(deduped)
        for item in deduped:
            digest = title_hash(str(item.get("title", "")))
            if (ticker, digest) in existing_pairs:
                result.duplicates_skipped += 1
                continue
            published = item.get("published_at")
            session.add(
                NewsItem(
                    # news_id is derived from (ticker, title-hash) so the same
                    # story synced for two tickers (or re-synced later) cannot
                    # collide on the primary key — dedup is the (ticker, hash)
                    # unique constraint's job.
                    news_id=f"{ticker}-{digest[:32]}",
                    ticker=ticker,
                    published_at=(
                        datetime.fromisoformat(str(published))
                        if published is not None
                        else datetime.now(tz=UTC)
                    ),
                    title=str(item["title"]),
                    summary=item.get("summary"),
                    url=str(item["url"]),
                    publisher=item.get("publisher"),
                    source=str(item.get("source", provider.name)),
                    hash=digest,
                )
            )
            existing_pairs.add((ticker, digest))
            result.inserted += 1
    await session.commit()
    return result
