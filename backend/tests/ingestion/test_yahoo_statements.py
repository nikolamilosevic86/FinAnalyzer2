"""Yahoo fundamentals-timeseries statements provider tests — recorded-shape fixtures only."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.ingestion.base import NoDataError, ProviderError, RateLimitError
from app.ingestion.yahoo_statements import YahooStatementsProvider
from app.sync.fundamentals import _validate_statement_row

_FIXTURES = Path(__file__).parent / "fixtures" / "yahoo"
_BASE_URL = "https://query1.finance.yahoo.com"

Handler = Callable[[httpx.Request], httpx.Response]


def _load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((_FIXTURES / name).read_text())
    return data


def _sap() -> dict[str, Any]:
    return _load("statements_sap_de.json")


def _provider(handler: Handler) -> YahooStatementsProvider:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=_BASE_URL)
    return YahooStatementsProvider(client=client)


def _respond(payload: dict[str, Any], status: int = 200) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=payload)

    return handler


def _result(payload: dict[str, Any], type_name: str) -> dict[str, Any]:
    results: list[dict[str, Any]] = payload["timeseries"]["result"]
    return next(r for r in results if r["meta"]["type"] == [type_name])


def _row(rows: list[dict[str, Any]], period: str, stmt_type: str) -> dict[str, Any]:
    return next(r for r in rows if r["period"] == period and r["stmt_type"] == stmt_type)


def _observation(as_of: str, raw: Any, period_type: str = "12M") -> dict[str, Any]:
    return {
        "asOfDate": as_of,
        "periodType": period_type,
        "currencyCode": "EUR",
        "reportedValue": {"raw": raw, "fmt": "x"},
    }


async def test_income_row_maps_yahoo_types_to_us_gaap_concepts() -> None:
    """Net income, gross profit and operating income land under EDGAR concept names."""
    rows = await _provider(_respond(_sap())).get_statements("SAP.DE")

    income = _row(rows, "FY2024", "income")
    assert income["values"]["NetIncomeLoss"] == 3.2e9
    assert income["values"]["GrossProfit"] == 2.6e10
    assert income["values"]["OperatingIncomeLoss"] == 6.4e9


async def test_balance_row_maps_yahoo_types_to_us_gaap_concepts() -> None:
    """Balance-sheet items land under the EDGAR concept names the pillars read."""
    rows = await _provider(_respond(_sap())).get_statements("SAP.DE")

    assert _row(rows, "FY2024", "balance")["values"] == {
        "Assets": 7.4237e10,
        "Liabilities": 3.3e10,
        "StockholdersEquity": 4.1e10,
        "AssetsCurrent": 2.1e10,
        "LiabilitiesCurrent": 1.6e10,
        "LongTermDebtNoncurrent": 5.5e9,
        "CommonStockSharesOutstanding": 1.17e9,
        "RetainedEarningsAccumulatedDeficit": 2.5e10,
    }


async def test_cashflow_row_maps_operating_cash_flow() -> None:
    """Operating cash flow becomes the EDGAR operating-activities concept."""
    rows = await _provider(_respond(_sap())).get_statements("SAP.DE")

    cashflow = _row(rows, "FY2023", "cashflow")
    assert cashflow["values"] == {"NetCashProvidedByUsedInOperatingActivities": 6.1e9}


async def test_rows_are_grouped_per_fiscal_year_and_statement_type() -> None:
    """Two fiscal years x three statements yield six rows, oldest first."""
    rows = await _provider(_respond(_sap())).get_statements("SAP.DE")

    assert [(r["period"], r["stmt_type"]) for r in rows] == [
        ("FY2023", "balance"),
        ("FY2023", "cashflow"),
        ("FY2023", "income"),
        ("FY2024", "balance"),
        ("FY2024", "cashflow"),
        ("FY2024", "income"),
    ]


async def test_row_shape_matches_edgar_statement_row() -> None:
    """Rows carry exactly the EDGAR keys, with filing metadata unknown (None)."""
    rows = await _provider(_respond(_sap())).get_statements("sap.de")

    assert _row(rows, "FY2024", "income") == {
        "ticker": "SAP.DE",
        "period": "FY2024",
        "period_end": "2024-12-31",
        "stmt_type": "income",
        "values": {
            "Revenues": 3.4177e10,
            "NetIncomeLoss": 3.2e9,
            "GrossProfit": 2.6e10,
            "OperatingIncomeLoss": 6.4e9,
        },
        "filed_at": None,
        "form": None,
        "fy": 2024,
        "fp": "FY",
        "currency": "EUR",
    }


async def test_rows_pass_sync_statement_validation() -> None:
    """Every row is accepted by the fundamentals sync validator (filed_at None is fine)."""
    rows = await _provider(_respond(_sap())).get_statements("SAP.DE")

    assert rows
    for row in rows:
        _validate_statement_row(row)


async def test_revenue_falls_back_to_operating_revenue_when_total_is_empty() -> None:
    """SAP.DE has no TotalRevenue; OperatingRevenue supplies Revenues."""
    rows = await _provider(_respond(_sap())).get_statements("SAP.DE")

    assert _row(rows, "FY2023", "income")["values"]["Revenues"] == 3.4721e10


async def test_total_revenue_wins_over_operating_revenue() -> None:
    """When both exist, TotalRevenue is the Revenues value."""
    payload = _sap()
    total = _result(payload, "annualTotalRevenue")
    total["annualTotalRevenue"] = [_observation("2024-12-31", 4.0e10)]

    rows = await _provider(_respond(payload)).get_statements("SAP.DE")

    assert _row(rows, "FY2024", "income")["values"]["Revenues"] == 4.0e10


async def test_missing_eps_leaves_key_absent_instead_of_zero() -> None:
    """With no diluted/basic EPS reported, EarningsPerShareDiluted is not fabricated."""
    rows = await _provider(_respond(_sap())).get_statements("SAP.DE")

    assert "EarningsPerShareDiluted" not in _row(rows, "FY2024", "income")["values"]


async def test_diluted_eps_maps_to_earnings_per_share_diluted() -> None:
    """Diluted EPS is exposed under the EDGAR EPS concept."""
    payload = _sap()
    _result(payload, "annualDilutedEPS")["annualDilutedEPS"] = [_observation("2024-12-31", 2.74)]

    rows = await _provider(_respond(payload)).get_statements("SAP.DE")

    assert _row(rows, "FY2024", "income")["values"]["EarningsPerShareDiluted"] == 2.74


async def test_basic_eps_used_when_diluted_eps_is_empty() -> None:
    """Basic EPS is the fallback for EarningsPerShareDiluted."""
    payload = _sap()
    _result(payload, "annualBasicEPS")["annualBasicEPS"] = [_observation("2024-12-31", 2.75)]

    rows = await _provider(_respond(payload)).get_statements("SAP.DE")

    assert _row(rows, "FY2024", "income")["values"]["EarningsPerShareDiluted"] == 2.75


async def test_diluted_eps_wins_over_basic_eps() -> None:
    """When both EPS series exist, diluted is used."""
    payload = _sap()
    _result(payload, "annualDilutedEPS")["annualDilutedEPS"] = [_observation("2024-12-31", 2.74)]
    _result(payload, "annualBasicEPS")["annualBasicEPS"] = [_observation("2024-12-31", 2.75)]

    rows = await _provider(_respond(payload)).get_statements("SAP.DE")

    assert _row(rows, "FY2024", "income")["values"]["EarningsPerShareDiluted"] == 2.74


async def test_non_finite_and_non_numeric_values_are_ignored() -> None:
    """NaN/inf/string/bool/null raws are skipped without failing the row."""
    payload = _sap()
    series = _result(payload, "annualNetIncome")["annualNetIncome"]
    series[1]["reportedValue"]["raw"] = float("nan")
    series[0]["reportedValue"]["raw"] = "3.2E9"
    _result(payload, "annualGrossProfit")["annualGrossProfit"][1]["reportedValue"]["raw"] = True
    _result(payload, "annualOperatingIncome")["annualOperatingIncome"][1] = None
    body = json.dumps(payload)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    rows = await _provider(handler).get_statements("SAP.DE")

    values = _row(rows, "FY2024", "income")["values"]
    assert "NetIncomeLoss" not in values
    assert "GrossProfit" not in values
    assert "OperatingIncomeLoss" not in values
    assert values["Revenues"] == 3.4177e10
    assert "NetIncomeLoss" not in _row(rows, "FY2023", "income")["values"]


async def test_infinite_value_is_ignored() -> None:
    """A non-finite raw (Infinity) is skipped, other values survive."""
    payload = _sap()
    _result(payload, "annualTotalAssets")["annualTotalAssets"][1]["reportedValue"]["raw"] = float(
        "inf"
    )
    body = json.dumps(payload)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    rows = await _provider(handler).get_statements("SAP.DE")

    assert "Assets" not in _row(rows, "FY2024", "balance")["values"]
    assert _row(rows, "FY2024", "balance")["values"]["Liabilities"] == 3.3e10


async def test_non_annual_period_types_are_ignored() -> None:
    """Only 12M observations count; a TTM point does not create a period."""
    payload = _sap()
    _result(payload, "annualNetIncome")["annualNetIncome"].append(
        _observation("2025-06-30", 9.9e9, period_type="TTM")
    )

    rows = await _provider(_respond(payload)).get_statements("SAP.DE")

    assert {r["period"] for r in rows} == {"FY2023", "FY2024"}


async def test_only_latest_five_fiscal_years_are_kept() -> None:
    """Seven years of history are trimmed to the five most recent."""
    payload = _sap()
    net_income = _result(payload, "annualNetIncome")
    net_income["annualNetIncome"] = [
        _observation(f"{year}-12-31", 1.0e9 + year) for year in range(2018, 2025)
    ]

    rows = await _provider(_respond(payload)).get_statements("SAP.DE")

    income_periods = sorted(r["period"] for r in rows if r["stmt_type"] == "income")
    assert income_periods == ["FY2020", "FY2021", "FY2022", "FY2023", "FY2024"]


async def test_non_calendar_fiscal_year_groups_by_calendar_year_of_as_of_date() -> None:
    """A March year-end is grouped under the calendar year of its asOfDate."""
    payload = _sap()
    _result(payload, "annualNetIncome")["annualNetIncome"] = [_observation("2024-03-31", 1.0e9)]

    rows = await _provider(_respond(payload)).get_statements("SAP.DE")

    row = _row(rows, "FY2024", "income")
    assert row["fy"] == 2024
    assert row["values"]["NetIncomeLoss"] == 1.0e9


async def test_period_end_is_latest_as_of_date_within_the_group() -> None:
    """Series with different as-of dates in one calendar year report the newest date."""
    payload = _sap()
    _result(payload, "annualNetIncome")["annualNetIncome"] = [_observation("2024-12-31", 1.0e9)]
    _result(payload, "annualGrossProfit")["annualGrossProfit"] = [_observation("2024-09-30", 2.0e9)]

    rows = await _provider(_respond(payload)).get_statements("SAP.DE")

    assert _row(rows, "FY2024", "income")["period_end"] == "2024-12-31"


async def test_request_uses_timeseries_path_types_and_browser_user_agent() -> None:
    """The request hits the symbol's timeseries path with annual types and a UA."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_sap())

    await _provider(handler).get_statements("sap.de")

    request = seen[0]
    assert request.url.path == "/ws/fundamentals-timeseries/v1/finance/timeseries/SAP.DE"
    assert request.headers["User-Agent"] == "Mozilla/5.0"
    types = request.url.params["type"].split(",")
    assert "annualTotalRevenue" in types
    assert "annualOperatingRevenue" in types
    assert "annualOperatingCashFlow" in types
    assert all(name.startswith("annual") for name in types)
    assert request.url.params["merge"] == "false"
    assert request.url.params["period1"] == "1500000000"
    assert int(request.url.params["period2"]) > 1_500_000_000


async def test_http_429_raises_rate_limit_error() -> None:
    """A 429 maps to RateLimitError so the chain can back off."""
    with pytest.raises(RateLimitError):
        await _provider(_respond({}, status=429)).get_statements("SAP.DE")


async def test_http_404_raises_no_data_error() -> None:
    """An unknown symbol (404) is 'no data', not a failure."""
    payload = _load("statements_not_found.json")
    with pytest.raises(NoDataError):
        await _provider(_respond(payload, status=404)).get_statements("ZZZZ.DE")


async def test_timeseries_error_object_raises_no_data_error() -> None:
    """A 200 body carrying timeseries.error is 'no data'."""
    payload = _load("statements_not_found.json")
    with pytest.raises(NoDataError):
        await _provider(_respond(payload)).get_statements("ZZZZ.DE")


async def test_empty_series_raises_no_data_error() -> None:
    """A symbol whose every annual series is empty has no usable data."""
    with pytest.raises(NoDataError):
        await _provider(_respond(_load("statements_empty.json"))).get_statements("EMPTY.DE")


async def test_empty_result_list_raises_no_data_error() -> None:
    """An empty result array is 'no data'."""
    with pytest.raises(NoDataError):
        await _provider(_respond({"timeseries": {"result": [], "error": None}})).get_statements(
            "EMPTY.DE"
        )


async def test_malformed_json_raises_provider_error() -> None:
    """A non-JSON 200 body is a provider failure."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>not json</html>")

    with pytest.raises(ProviderError) as excinfo:
        await _provider(handler).get_statements("SAP.DE")
    assert not isinstance(excinfo.value, NoDataError)


async def test_schema_violation_raises_provider_error() -> None:
    """A JSON body without the timeseries envelope is a provider failure."""
    with pytest.raises(ProviderError) as excinfo:
        await _provider(_respond({"unexpected": 1})).get_statements("SAP.DE")
    assert not isinstance(excinfo.value, NoDataError)


async def test_server_error_raises_provider_error() -> None:
    """A 500 is a provider failure, not 'no data'."""
    with pytest.raises(ProviderError) as excinfo:
        await _provider(_respond({}, status=500)).get_statements("SAP.DE")
    assert not isinstance(excinfo.value, NoDataError)


async def test_transport_error_raises_provider_error() -> None:
    """Connection failures map to ProviderError."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(ProviderError):
        await _provider(handler).get_statements("SAP.DE")


@pytest.mark.parametrize("symbol", ["", "SAP DE", "../etc/passwd", "A" * 21, "SAP.DE?x=1"])
async def test_invalid_symbol_is_rejected_before_any_request(symbol: str) -> None:
    """Symbols failing the validation regex never reach the network."""
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=_sap())

    with pytest.raises(ProviderError):
        await _provider(handler).get_statements(symbol)
    assert calls == []


async def test_a_fiscal_year_ending_in_early_january_belongs_to_the_prior_year() -> None:
    payload = _sap()
    _result(payload, "annualNetIncome")["annualNetIncome"] = [
        _observation("2022-01-01", 200.0),
        _observation("2022-12-31", 300.0),
    ]
    body = json.dumps(payload)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    rows = await _provider(handler).get_statements("SAP.DE")

    assert _row(rows, "FY2021", "income")["values"]["NetIncomeLoss"] == 200.0
    assert _row(rows, "FY2022", "income")["values"]["NetIncomeLoss"] == 300.0
