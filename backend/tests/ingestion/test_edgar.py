"""EDGAR provider tests (P0.6) — fixture-based, no live calls."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.ingestion.base import NoDataError, ProviderError
from app.ingestion.edgar import EdgarProvider

sys.path.insert(0, str(Path(__file__).parent / "fixtures" / "edgar"))
from company_tickers import (  # noqa: E402
    COMPANY_FACTS,
    COMPANY_TICKERS,
    COMPANY_TICKERS_EXCHANGE,
)


def _transport(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://www.sec.gov")


async def test_company_tickers_parses_cik_and_currency() -> None:
    """Universe parsing maps the exchange file to rows with CIK, USD, exchange."""
    seen_headers: dict[str, str] = {}
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.update(dict(request.headers))
        seen_paths.append(request.url.path)
        return httpx.Response(200, json=COMPANY_TICKERS_EXCHANGE)

    provider = EdgarProvider(client=_transport(handler))
    # The declared User-Agent is a client default (SEC fair-access policy).
    assert "FinAnalyzer2" in provider.client.headers.get("user-agent", "")

    universe = await provider.get_universe()

    assert seen_paths == ["/files/company_tickers_exchange.json"]
    nvda = next(row for row in universe if row["ticker"] == "NVDA")
    assert nvda["cik"] == "0001045810"
    assert nvda["name"] == "NVIDIA CORP"
    assert nvda["currency"] == "USD"
    assert nvda["exchange"] == "Nasdaq"


async def test_universe_excludes_otc_and_unlisted_exchanges() -> None:
    """Only listed exchanges (Nasdaq/NYSE/AMEX/CBOE) pass the US screen."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=COMPANY_TICKERS_EXCHANGE)

    provider = EdgarProvider(client=_transport(handler))
    universe = await provider.get_universe()

    tickers = {row["ticker"] for row in universe}
    assert tickers == {"NVDA", "MSFT", "AAPL", "BRK-B", "CBOE", "EXAM"}
    assert "EXOTC" not in tickers  # OTC excluded
    assert "EXNUL" not in tickers  # no exchange excluded


def _facts_handler(facts: dict[str, Any], calls: list[str] | None = None) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request.url.path)
        if "companyfacts" in str(request.url):
            return httpx.Response(200, json=facts)
        return httpx.Response(200, json=COMPANY_TICKERS)

    return handler


def _row(rows: list[dict[str, Any]], period: str, stmt_type: str) -> dict[str, Any]:
    return next(r for r in rows if r["period"] == period and r["stmt_type"] == stmt_type)


async def test_companyfacts_aggregates_annual_rows_per_period_and_type() -> None:
    """Facts aggregate into one row per (period, stmt_type) with a values map.

    Replaces the former per-observation shape, which lacked ``period`` and
    ``stmt_type`` and so failed sync validation (regression).
    """
    provider = EdgarProvider(client=_transport(_facts_handler(COMPANY_FACTS)))
    statements = await provider.get_statements("NVDA")

    income = _row(statements, "FY2024", "income")
    assert income["ticker"] == "NVDA"
    assert income["period_end"] == "2024-01-28"
    assert income["values"] == {"Revenues": 60922000000, "NetIncomeLoss": 29760000000}
    assert income["filed_at"] == "2024-02-21"
    assert income["form"] == "10-K"
    assert income["fp"] == "FY"
    balance = _row(statements, "FY2024", "balance")
    assert balance["values"] == {
        "Assets": 65728000000,
        "CommonStockSharesOutstanding": 2464000000,
    }
    cashflow = _row(statements, "FY2024", "cashflow")
    assert cashflow["values"] == {"NetCashProvidedByUsedInOperatingActivities": 28090000000}
    assert all(
        "AccountsPayableCurrent" not in row["values"] for row in statements
    )  # unmapped concept ignored


async def test_companyfacts_groups_by_period_end_year_keeping_latest_filing() -> None:
    """Prior-year comparatives land in their own period; latest filing wins."""
    provider = EdgarProvider(client=_transport(_facts_handler(COMPANY_FACTS)))
    statements = await provider.get_statements("NVDA")

    fy2023 = _row(statements, "FY2023", "income")
    assert fy2023["period_end"] == "2023-01-29"
    # Restated value from the 2024-02-21 10-K beats the 2023-02-24 original.
    assert fy2023["values"]["Revenues"] == 26970000000
    assert fy2023["values"]["NetIncomeLoss"] == 4368000000
    assert fy2023["filed_at"] == "2024-02-21"


async def test_companyfacts_excludes_quarterly_and_partial_year_durations() -> None:
    """10-Q observations and sub-annual 10-K durations are not annual values."""
    provider = EdgarProvider(client=_transport(_facts_handler(COMPANY_FACTS)))
    statements = await provider.get_statements("NVDA")

    assert {row["period"] for row in statements} == {"FY2024", "FY2023"}
    revenues = {row["values"].get("Revenues") for row in statements}
    assert 22103000000 not in revenues  # Q4 span inside the 10-K
    assert 26044000000 not in revenues  # 10-Q


def _annual_obs(year: int, val: int, *, instant: bool = False) -> dict[str, Any]:
    obs: dict[str, Any] = {
        "end": f"{year}-12-31",
        "val": val,
        "fy": year,
        "fp": "FY",
        "form": "10-K",
        "filed": f"{year + 1}-02-15",
    }
    if not instant:
        obs["start"] = f"{year}-01-01"
    return obs


async def test_companyfacts_revenue_from_contract_exposed_as_revenues() -> None:
    """ASC 606 revenue is exposed as ``Revenues`` when Revenues is absent."""
    facts = {
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {"USD": [_annual_obs(2024, 500)]}
                },
                "GrossProfit": {"units": {"USD": [_annual_obs(2024, 200)]}},
            }
        }
    }
    provider = EdgarProvider(client=_transport(_facts_handler(facts)))
    statements = await provider.get_statements("NVDA")

    income = _row(statements, "FY2024", "income")
    assert income["values"]["Revenues"] == 500
    assert income["values"]["GrossProfit"] == 200


async def test_companyfacts_maps_f_score_balance_concepts() -> None:
    """Concepts the F-Score reads (current assets/liabilities, LT debt) are kept."""
    facts = {
        "facts": {
            "us-gaap": {
                "AssetsCurrent": {"units": {"USD": [_annual_obs(2024, 80, instant=True)]}},
                "LiabilitiesCurrent": {"units": {"USD": [_annual_obs(2024, 40, instant=True)]}},
                "LongTermDebtNoncurrent": {"units": {"USD": [_annual_obs(2024, 50, instant=True)]}},
            }
        }
    }
    provider = EdgarProvider(client=_transport(_facts_handler(facts)))
    statements = await provider.get_statements("NVDA")

    assert _row(statements, "FY2024", "balance")["values"] == {
        "AssetsCurrent": 80,
        "LiabilitiesCurrent": 40,
        "LongTermDebtNoncurrent": 50,
    }


async def test_companyfacts_maps_eps_and_retained_earnings() -> None:
    """Diluted EPS (``USD/shares`` unit) and retained earnings are aggregated.

    Retained earnings feed the Altman Z-score; EPS is read from a non-USD
    unit key, so aggregation must not assume ``units["USD"]``.
    """
    provider = EdgarProvider(client=_transport(_facts_handler(COMPANY_FACTS)))
    statements = await provider.get_statements("NVDA")

    assert _row(statements, "FY2023", "income")["values"]["EarningsPerShareDiluted"] == 1.74
    balance = _row(statements, "FY2023", "balance")
    assert balance["values"]["RetainedEarningsAccumulatedDeficit"] == 10171000000


async def test_companyfacts_returns_five_most_recent_fiscal_years() -> None:
    """Only the five most recent fiscal years are returned."""
    facts = {
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {"USD": [_annual_obs(year, year) for year in range(2015, 2025)]}
                }
            }
        }
    }
    provider = EdgarProvider(client=_transport(_facts_handler(facts)))
    statements = await provider.get_statements("NVDA")

    assert {row["period"] for row in statements} == {
        "FY2020",
        "FY2021",
        "FY2022",
        "FY2023",
        "FY2024",
    }


async def test_ticker_map_cached_across_statement_calls() -> None:
    """The ticker→CIK file is downloaded once per provider, not per ticker."""
    calls: list[str] = []
    provider = EdgarProvider(client=_transport(_facts_handler(COMPANY_FACTS, calls)))

    await provider.get_statements("NVDA")
    await provider.get_statements("MSFT")

    assert calls.count("/files/company_tickers.json") == 1


async def test_transport_error_raises_provider_error() -> None:
    """Network/TLS failures map to ProviderError (error-as-data contract)."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    provider = EdgarProvider(client=_transport(handler))
    with pytest.raises(ProviderError, match="edgar"):
        await provider.get_universe()


async def test_missing_ticker_raises_no_data() -> None:
    """A CIK with no facts raises NoDataError, not a generic error."""

    def handler(request: httpx.Request) -> httpx.Response:
        if "companyfacts" in str(request.url):
            return httpx.Response(200, json={"cik": 1, "entityName": "X", "facts": {}})
        # Ticker lookup: the unknown ticker is not in the file.
        return httpx.Response(200, json={})

    provider = EdgarProvider(client=_transport(handler))
    with pytest.raises(NoDataError):
        await provider.get_statements("ZZZZ")


async def test_http_error_raises_provider_error() -> None:
    """Non-200 responses raise ProviderError with the status code."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="service unavailable")

    provider = EdgarProvider(client=_transport(handler))
    with pytest.raises(ProviderError, match="503"):
        await provider.get_universe()


async def test_companyfacts_requested_from_data_sec_gov_host() -> None:
    """XBRL APIs live on data.sec.gov (www.sec.gov answers 404 for them)."""
    hosts: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        hosts[request.url.path] = request.url.host
        if "companyfacts" in request.url.path:
            return httpx.Response(200, json=COMPANY_FACTS)
        return httpx.Response(200, json=COMPANY_TICKERS)

    provider = EdgarProvider(client=_transport(handler))
    await provider.get_statements("NVDA")

    facts_path = next(path for path in hosts if "companyfacts" in path)
    assert hosts[facts_path] == "data.sec.gov"
    assert hosts["/files/company_tickers.json"] == "www.sec.gov"


def _fy_obs(end: str, val: float, *, start: str | None = None, filed: str = "2026-02-20") -> dict:
    obs: dict[str, Any] = {
        "end": end,
        "val": val,
        "fy": int(end[:4]),
        "fp": "FY",
        "form": "10-K",
        "filed": filed,
    }
    if start is not None:
        obs["start"] = start
    return obs


def _concept(unit: str, *observations: dict) -> dict:
    return {"units": {unit: list(observations)}}


async def _statements_for(us_gaap: dict, dei: dict | None = None) -> list[dict[str, Any]]:
    facts: dict[str, Any] = {"cik": 1, "facts": {"us-gaap": us_gaap}}
    if dei is not None:
        facts["facts"]["dei"] = dei
    provider = EdgarProvider(client=_transport(_facts_handler(facts)))
    return await provider.get_statements("NVDA")


def _values(rows: list[dict[str, Any]], period: str = "FY2025") -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for row in rows:
        if row["period"] == period:
            merged.update(row["values"])
    return merged


async def test_revenue_falls_back_to_alternative_revenue_concepts() -> None:
    rows = await _statements_for(
        {
            "SalesRevenueNet": _concept("USD", _fy_obs("2025-12-31", 900.0, start="2025-01-01")),
            "NetIncomeLoss": _concept("USD", _fy_obs("2025-12-31", 90.0, start="2025-01-01")),
        }
    )

    assert _values(rows)["Revenues"] == 900.0


async def test_shares_fall_back_to_the_cover_page_count_then_weighted_average() -> None:
    cover = _concept("shares", _fy_obs("2026-02-10", 1_000.0, filed="2026-02-20"))
    weighted = _concept("shares", _fy_obs("2025-12-31", 950.0, start="2025-01-01"))
    income = {"NetIncomeLoss": _concept("USD", _fy_obs("2025-12-31", 90.0, start="2025-01-01"))}

    with_cover = await _statements_for(
        {**income, "WeightedAverageNumberOfDilutedSharesOutstanding": weighted},
        dei={"EntityCommonStockSharesOutstanding": cover},
    )
    weighted_only = await _statements_for(
        {**income, "WeightedAverageNumberOfDilutedSharesOutstanding": weighted}
    )

    assert _values(with_cover)["CommonStockSharesOutstanding"] == 1_000.0
    assert _values(weighted_only)["CommonStockSharesOutstanding"] == 950.0


async def test_reported_shares_outstanding_win_over_fallbacks() -> None:
    rows = await _statements_for(
        {
            "NetIncomeLoss": _concept("USD", _fy_obs("2025-12-31", 90.0, start="2025-01-01")),
            "CommonStockSharesOutstanding": _concept("shares", _fy_obs("2025-12-31", 800.0)),
            "WeightedAverageNumberOfDilutedSharesOutstanding": _concept(
                "shares", _fy_obs("2025-12-31", 950.0, start="2025-01-01")
            ),
        }
    )

    assert _values(rows)["CommonStockSharesOutstanding"] == 800.0


async def test_equity_and_eps_fall_back_per_period_not_per_company() -> None:
    """A stale primary concept (last reported 2023) must not hide the fresh alias."""
    rows = await _statements_for(
        {
            "StockholdersEquity": _concept("USD", _fy_obs("2023-12-31", 10.0)),
            "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": _concept(
                "USD", _fy_obs("2025-12-31", 55.0)
            ),
            "EarningsPerShareBasicAndDiluted": _concept(
                "USD/shares", _fy_obs("2025-12-31", 2.5, start="2025-01-01")
            ),
        }
    )

    values = _values(rows)
    assert values["StockholdersEquity"] == 55.0
    assert values["EarningsPerShareDiluted"] == 2.5


async def test_cover_page_share_count_does_not_split_the_fiscal_year() -> None:
    """The cover date follows year-end; every row of one fiscal year keeps one period_end."""
    rows = await _statements_for(
        {
            "NetIncomeLoss": _concept("USD", _fy_obs("2025-12-31", 90.0, start="2025-01-01")),
            "StockholdersEquity": _concept("USD", _fy_obs("2025-12-31", 500.0)),
        },
        dei={
            "EntityCommonStockSharesOutstanding": _concept(
                "shares", _fy_obs("2026-02-10", 1_000.0, filed="2026-02-20")
            )
        },
    )

    fy2025 = [row for row in rows if row["period"] == "FY2025"]

    assert {row["period_end"] for row in fy2025} == {"2025-12-31"}
    assert _values(rows)["CommonStockSharesOutstanding"] == 1_000.0


async def test_unknown_company_facts_are_no_data_not_a_retried_provider_error() -> None:
    """EDGAR answers 404 for filers without XBRL facts: a definitive answer, never retried."""

    def handler(request: httpx.Request) -> httpx.Response:
        if "companyfacts" in str(request.url):
            return httpx.Response(404, text="not found")
        return httpx.Response(200, json=COMPANY_TICKERS)

    provider = EdgarProvider(client=_transport(handler))

    with pytest.raises(NoDataError):
        await provider.get_statements("NVDA")


async def test_concurrent_first_lookups_download_the_ticker_file_once() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if "companyfacts" in str(request.url):
            return httpx.Response(404, text="not found")
        return httpx.Response(200, json=COMPANY_TICKERS)

    provider = EdgarProvider(client=_transport(handler))

    await asyncio.gather(*(provider._cik_for("NVDA") for _ in range(8)))

    assert paths.count("/files/company_tickers.json") == 1


async def _first_reported(us_gaap: dict, dei: dict | None = None) -> list[dict[str, Any]]:
    facts: dict[str, Any] = {"cik": 1, "facts": {"us-gaap": us_gaap}}
    if dei is not None:
        facts["facts"]["dei"] = dei
    provider = EdgarProvider(client=_transport(_facts_handler(facts)))
    return await provider.get_first_reported_facts("NVDA")


def _fact(rows: list[dict[str, Any]], concept: str, end: str) -> dict[str, Any]:
    return next(r for r in rows if r["concept"] == concept and r["period_end"].isoformat() == end)


async def test_first_reported_facts_keep_the_original_value_and_filing_date() -> None:
    """A restatement filed later must not leak into what the market knew at the time."""
    rows = await _first_reported(
        {
            "Revenues": _concept(
                "USD",
                _fy_obs("2022-12-31", 100.0, start="2022-01-01", filed="2023-02-20"),
                _fy_obs("2022-12-31", 110.0, start="2022-01-01", filed="2024-02-20"),
            )
        }
    )

    revenue = _fact(rows, "revenue", "2022-12-31")
    assert revenue["value"] == 100.0
    assert revenue["filed_on"].isoformat() == "2023-02-20"


async def test_first_reported_facts_cover_the_whole_filing_history() -> None:
    """ML training needs every fiscal year, not just the five the statement store keeps."""
    observations = [
        _fy_obs(f"{year}-12-31", float(year), start=f"{year}-01-01", filed=f"{year + 1}-02-20")
        for year in range(2009, 2026)
    ]
    rows = await _first_reported({"NetIncomeLoss": _concept("USD", *observations)})

    assert len([r for r in rows if r["concept"] == "net_income"]) == 17


async def test_first_reported_facts_prefer_the_canonical_concept_over_an_alias() -> None:
    rows = await _first_reported(
        {
            "SalesRevenueNet": _concept(
                "USD", _fy_obs("2020-12-31", 90.0, start="2020-01-01", filed="2021-02-01")
            ),
            "Revenues": _concept(
                "USD", _fy_obs("2020-12-31", 95.0, start="2020-01-01", filed="2021-02-10")
            ),
        }
    )

    assert _fact(rows, "revenue", "2020-12-31")["value"] == 95.0


async def test_first_reported_facts_skip_quarters_and_non_numeric_values() -> None:
    quarter = {**_fy_obs("2021-03-31", 5.0, start="2021-01-01"), "fp": "Q1", "form": "10-Q"}
    bad = {**_fy_obs("2021-12-31", 0.0, start="2021-01-01"), "val": "n/a"}
    rows = await _first_reported({"NetIncomeLoss": _concept("USD", quarter, bad)})

    assert rows == []


async def test_first_reported_cover_shares_keep_their_own_date() -> None:
    """Cover-page share counts are dated when counted, so split factors apply from that day."""
    rows = await _first_reported(
        {"Assets": _concept("USD", _fy_obs("2024-12-31", 1_000.0, filed="2025-02-20"))},
        dei={
            "EntityCommonStockSharesOutstanding": _concept(
                "shares", _fy_obs("2025-02-10", 50.0, filed="2025-02-20")
            )
        },
    )

    shares = _fact(rows, "cover_shares", "2025-02-10")
    assert shares["value"] == 50.0
    assert shares["filed_on"].isoformat() == "2025-02-20"


async def test_52_53_week_fiscal_years_keep_one_row_each() -> None:
    """Years ending 2021-01-02, 2022-01-01 and 2022-12-31 are three fiscal years."""
    rows = await _statements_for(
        {
            "NetIncomeLoss": _concept(
                "USD",
                _fy_obs("2021-01-02", 100.0, start="2020-01-05", filed="2021-02-20"),
                _fy_obs("2022-01-01", 200.0, start="2021-01-03", filed="2022-02-20"),
                _fy_obs("2022-12-31", 300.0, start="2022-01-02", filed="2023-02-20"),
            )
        }
    )

    by_period = {r["period"]: r["values"]["NetIncomeLoss"] for r in rows}
    assert by_period == {"FY2020": 100.0, "FY2021": 200.0, "FY2022": 300.0}
