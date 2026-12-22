"""Recorded EDGAR API responses for fixture-based tests (no live calls).

The ``company_tickers.json`` shape is a dict of str(index) -> company record.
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
                        {
                            "start": "2024-01-29",
                            "end": "2024-04-28",
                            "val": 26044000000,
                            "fy": 2024,
                            "fp": "Q1",
                            "form": "10-Q",
                            "filed": "2024-05-22",
                        },
                        {
                            "start": "2024-04-29",
                            "end": "2024-07-28",
                            "val": 30040000000,
                            "fy": 2024,
                            "fp": "Q2",
                            "form": "10-Q",
                            "filed": "2024-08-28",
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
                            "fy": 2024,
                            "fp": "Q1",
                            "form": "10-Q",
                            "filed": "2024-05-22",
                        }
                    ]
                },
            },
        }
    },
}
