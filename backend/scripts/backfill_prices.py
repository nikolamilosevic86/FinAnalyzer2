"""One-time full-history price backfill (P1.1, design §8.1 prerequisite).

Fetches ≥ 10 years of daily bars per ticker where available, resumable
(already-stored dates are skipped by the upsert), rate-limited by the
provider's own limiter.

Usage (from backend/): ``.venv/bin/python scripts/backfill_prices.py``
Optional: ``--tickers AAPL,MSFT`` (default: every active company row).
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from app.db.models import Company
from app.db.session import get_engine
from app.ingestion.yfinance import YFinanceProvider
from app.sync.prices import sync_prices
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker


def _parse_args() -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description="Full-history price backfill")
    parser.add_argument("--tickers", default="", help="comma-separated tickers")
    return parser.parse_args()


async def _active_tickers(only: list[str]) -> list[str]:
    """Resolve the ticker list: explicit argument or all active companies."""
    if only:
        return only
    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    async with factory() as session:
        rows = (
            await session.execute(select(Company.ticker).where(Company.active.is_(True)))
        ).scalars()
        return list(rows)


async def main() -> int:
    """Run the backfill; returns a process exit code."""
    args = _parse_args()
    only = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    tickers = await _active_tickers(only)
    provider = YFinanceProvider()
    print(f"Backfilling {len(tickers)} tickers (10 years of daily bars)…")

    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    succeeded, failed = 0, []
    for i, ticker in enumerate(tickers, start=1):
        async with factory() as session:
            result = await sync_prices(session, provider, [ticker], period="10y")
        if result.succeeded:
            succeeded += 1
            print(
                f"[{i}/{len(tickers)}] {ticker}: {result.rows_upserted} rows, "
                f"52w {result.indicators[ticker]['low_52w']}–"
                f"{result.indicators[ticker]['high_52w']}"
            )
        else:
            failed.append(ticker)
            print(f"[{i}/{len(tickers)}] {ticker}: FAILED — {result.failed.get(ticker)}")

    print(f"\nDone: {succeeded} ok, {len(failed)} failed")
    return 1 if failed and succeeded == 0 else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
