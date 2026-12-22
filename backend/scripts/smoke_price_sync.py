"""Manual P0 exit-criteria smoke: live price sync for 50 tickers.

Run once from backend/: ``.venv/bin/python scripts/smoke_price_sync.py``
Not part of CI (live vendor calls are forbidden in the test suite).
"""

from __future__ import annotations

import asyncio
import sys

from app.ingestion.yfinance import YFinanceProvider

TICKERS = [
    "AAPL",
    "MSFT",
    "NVDA",
    "JPM",
    "XOM",
    "UNH",
    "WMT",
    "BA",
    "NEE",
    "KO",
    "PG",
    "JNJ",
    "V",
    "HD",
    "MRK",
    "CVX",
    "ABBV",
    "PEP",
    "COST",
    "ADBE",
    "CRM",
    "AMD",
    "NFLX",
    "DIS",
    "INTC",
    "T",
    "VZ",
    "BAC",
    "C",
    "GS",
    "ASML",
    "SAP",
    "MC.PA",
    "OR.PA",
    "TTE.PA",
    "SHEL.L",
    "AZN.L",
    "HSBA.L",
    "SIE.DE",
    "ALV.DE",
    "DTE.DE",
    "BAS.DE",
    "BMW.DE",
    "AIR.PA",
    "ENEL.MI",
    "ENEL.MI",
    "ISP.MI",
    "ENI.MI",
    "SAN.MC",
    "ITX.MC",
]


async def main() -> int:
    """Sync prices for all tickers; report failures."""
    provider = YFinanceProvider()
    ok, failed = 0, []
    for ticker in TICKERS:
        try:
            prices = await provider.get_prices(ticker)
            ok += 1
            latest = prices[-1]["date"]
            print(f"{ticker}: {len(prices)} bars, latest {latest}")
        except Exception as exc:  # noqa: BLE001 — smoke report, not production
            failed.append((ticker, f"{type(exc).__name__}: {exc}"))
            print(f"{ticker}: FAILED {type(exc).__name__}: {exc}")
    print(f"\n{ok}/{len(TICKERS)} tickers synced, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
