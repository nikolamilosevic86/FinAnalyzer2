"""One-time ~1-year news backfill (P1.3, design §5.3 job 4).

Usage (from backend/): ``.venv/bin/python scripts/backfill_news.py``
Optional: ``--tickers AAPL,MSFT`` (default: every active company row).
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from app.db.models import Company
from app.db.session import get_engine
from app.ingestion.chain import ProviderChain
from app.ingestion.finnhub import FinnhubProvider
from app.ingestion.yfinance import YFinanceProvider
from app.sync.news import sync_news
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker


def _parse_args() -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description="1-year news backfill")
    parser.add_argument("--tickers", default="", help="comma-separated tickers")
    return parser.parse_args()


async def _load_universe(only: list[str]) -> tuple[list[str], set[str]]:
    """Return (tickers, eu_tickers) from the company table."""
    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    async with factory() as session:
        rows = (await session.execute(select(Company).where(Company.active.is_(True)))).scalars()
        companies = list(rows)
    if only:
        wanted = set(only)
        companies = [c for c in companies if c.ticker in wanted]
    tickers = [c.ticker for c in companies]
    eu = {c.ticker for c in companies if c.is_eurostoxx50 or c.is_dax}
    return tickers, eu


async def main() -> int:
    """Run the backfill; returns a process exit code."""
    args = _parse_args()
    only = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    tickers, eu = await _load_universe(only)
    print(f"Backfilling news for {len(tickers)} tickers ({len(eu)} EU)…")

    import os

    finnhub_key = os.environ.get("FINNHUB_API_KEY", "")
    providers = []
    if finnhub_key:
        providers.append(FinnhubProvider(api_key=finnhub_key))
    providers.append(YFinanceProvider())
    chain = ProviderChain(providers)

    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    total = 0
    for i, ticker in enumerate(tickers, start=1):
        async with factory() as session:
            result = await sync_news(session, chain, [ticker], eu_tickers=eu)
        total += result.inserted
        print(f"[{i}/{len(tickers)}] {ticker}: +{result.inserted} items")

    print(f"\nDone: {total} items inserted")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
