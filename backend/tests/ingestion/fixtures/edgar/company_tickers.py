"""Recorded EDGAR API responses for fixture-based tests (no live calls).

The ``company_tickers.json`` shape is a dict of str(index) -> company record.
The ``company_tickers_exchange.json`` shape is ``{"fields": [...], "data":
[[cik, name, ticker, exchange], ...]}``; exchange values seen live include
Nasdaq, NYSE, OTC, CBOE, TXSE and null.
"""

COMPANY_TICKERS = {
    "0": {
        "cik_str": 1045810,
        "ticker": "NVDA",
        "title": "NVIDIA Corp",
    },
    "1": {
        "cik_str": 789019,
        "ticker": "MSFT",
        "title": "MICROSOFT CORP",
    },
    "2": {
        "cik_str": 320193,
        "ticker": "AAPL",
        "title": "Apple Inc.",
    },
}

COMPANY_TICKERS_EXCHANGE = {
    "fields": ["cik", "name", "ticker", "exchange"],
    "data": [
        [1045810, "NVIDIA CORP", "NVDA", "Nasdaq"],
        [789019, "MICROSOFT CORP", "MSFT", "Nasdaq"],
        [320193, "Apple Inc.", "AAPL", "Nasdaq"],
        [1067983, "BERKSHIRE HATHAWAY INC", "BRK-B", "NYSE"],
        [1374310, "Cboe Global Markets, Inc.", "CBOE", "CBOE"],
        [1001288, "Example American Corp", "EXAM", "NYSE American"],
        [1856028, "Example Otc Holdings", "EXOTC", "OTC"],
        [1912345, "Example Unlisted Inc", "EXNUL", None],
        [1998765, "Example Texas Listing Inc", "EXTX", "TXSE"],
    ],
}

# companyfacts subset for one CIK: the concepts the ingestion maps to
# statements. Dates and values are realistic EDGAR XBRL shapes.
COMPANY_FACTS = {
    "cik": 1045810,
    "entityName": "NVIDIA CORP",
    "facts": {
        "us-gaap": {
            "Revenues": {
                "label": "Revenues",
                "units": {
                    "USD": [
                        # Quarterly 10-Q observations: excluded (not annual).
                        {
                            "start": "2024-01-29",
                            "end": "2024-04-28",
                            "val": 26044000000,
                            "fy": 2025,
                            "fp": "Q1",
                            "form": "10-Q",
                            "filed": "2024-05-22",
                        },
                        {
                            "start": "2024-04-29",
                            "end": "2024-07-28",
                            "val": 30040000000,
                            "fy": 2025,
                            "fp": "Q2",
                            "form": "10-Q",
                            "filed": "2024-08-28",
                        },
                        # FY2023 as originally reported in the FY2023 10-K.
                        {
                            "start": "2022-01-31",
                            "end": "2023-01-29",
                            "val": 26974000000,
                            "fy": 2023,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2023-02-24",
                        },
                        # FY2024 10-K: current year + prior-year comparative
                        # (same fy=2024 tag; grouped by period_end year).
                        {
                            "start": "2023-01-30",
                            "end": "2024-01-28",
                            "val": 60922000000,
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2024-02-21",
                        },
                        {
                            "start": "2022-01-31",
                            "end": "2023-01-29",
                            "val": 26970000000,
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2024-02-21",
                        },
                        # Fourth-quarter duration inside the 10-K (fp=FY but a
                        # ~3-month span): excluded.
                        {
                            "start": "2023-10-30",
                            "end": "2024-01-28",
                            "val": 22103000000,
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2024-02-21",
                        },
                    ]
                },
            },
            "NetIncomeLoss": {
                "label": "Net Income (Loss) Attributable to Parent",
                "units": {
                    "USD": [
                        {
                            "start": "2024-01-29",
                            "end": "2024-04-28",
                            "val": 14881000000,
                            "fy": 2025,
                            "fp": "Q1",
                            "form": "10-Q",
                            "filed": "2024-05-22",
                        },
                        {
                            "start": "2023-01-30",
                            "end": "2024-01-28",
                            "val": 29760000000,
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2024-02-21",
                        },
                        {
                            "start": "2022-01-31",
                            "end": "2023-01-29",
                            "val": 4368000000,
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2024-02-21",
                        },
                    ]
                },
            },
            "Assets": {
                "label": "Assets",
                "units": {
                    "USD": [
                        {
                            "end": "2024-01-28",
                            "val": 65728000000,
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2024-02-21",
                        },
                        {
                            "end": "2023-01-29",
                            "val": 41182000000,
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2024-02-21",
                        },
                    ]
                },
            },
            "CommonStockSharesOutstanding": {
                "label": "Common Stock, Shares, Outstanding",
                "units": {
                    "shares": [
                        {
                            "end": "2024-01-28",
                            "val": 2464000000,
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2024-02-21",
                        },
                    ]
                },
            },
            "NetCashProvidedByUsedInOperatingActivities": {
                "label": "Net Cash Provided by (Used in) Operating Activities",
                "units": {
                    "USD": [
                        {
                            "start": "2023-01-30",
                            "end": "2024-01-28",
                            "val": 28090000000,
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2024-02-21",
                        },
                    ]
                },
            },
            # Per-share concept: unit key is "USD/shares", not "USD".
            "EarningsPerShareDiluted": {
                "label": "Earnings Per Share, Diluted",
                "units": {
                    "USD/shares": [
                        {
                            "start": "2022-01-31",
                            "end": "2023-01-29",
                            "val": 1.74,
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2024-02-21",
                        },
                    ]
                },
            },
            "RetainedEarningsAccumulatedDeficit": {
                "label": "Retained Earnings (Accumulated Deficit)",
                "units": {
                    "USD": [
                        {
                            "end": "2023-01-29",
                            "val": 10171000000,
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2024-02-21",
                        },
                    ]
                },
            },
            # Not mapped into the statement store: ignored.
            "AccountsPayableCurrent": {
                "label": "Accounts Payable, Current",
                "units": {
                    "USD": [
                        {
                            "end": "2024-01-28",
                            "val": 2699000000,
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2024-02-21",
                        },
                    ]
                },
            },
        }
    },
}
