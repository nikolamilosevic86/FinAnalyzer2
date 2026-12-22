"""Recorded Finnhub API responses for fixture-based tests."""

FINNHUB_NEWS = [
    {
        "category": "company news",
        "datetime": 1766200000,
        "headline": "Nvidia beats Q3 estimates",
        "id": 5085164,
        "image": "",
        "related": "NVDA",
        "source": "CNBC",
        "summary": "Shares soared after better-than-expected results.",
        "url": "https://www.cnbc.com/2026/12/20/nvidia-q3.html",
    }
]

FINNHUB_RECOMMENDATIONS = [
    {
        "buy": 24,
        "hold": 7,
        "period": "2026-12-01",
        "sell": 0,
        "strongBuy": 13,
        "strongSell": 0,
        "symbol": "NVDA",
    }
]

FINNHUB_INSIDER = {
    "data": [
        {
            "name": "Jensen Huang",
            "share": 57234,
            "change": -1250,
            "filingDate": "2026-11-19",
            "transactionDate": "2026-11-14",
            "transactionCode": "S",
            "transactionPrice": 178.42,
        }
    ],
    "symbol": "NVDA",
}

FINNHUB_EARNINGS_CALENDAR = {
    "earningsCalendar": [
        {
            "date": "2027-02-25",
            "epsActual": None,
            "epsEstimate": 1.35,
            "hour": "amc",
            "quarter": 4,
            "revenueActual": None,
            "revenueEstimate": 62000000000,
            "symbol": "NVDA",
            "year": 2026,
        }
    ]
}

FINNHUB_PEERS = ["AMD", "INTC", "QCOM", "AVGO"]
