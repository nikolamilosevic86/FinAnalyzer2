"""Contract-test harness tests (P0.9) — design §5.1.2.

The harness verifies provider contracts (schema, failure modes, freshness)
against the golden-ticker set. In CI it runs against fixture-backed stubs;
the live CLI path is exercised manually on a schedule, never per-commit.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from app.ingestion.base import DataProvider, NoDataError
from app.ingestion.chain import ProviderChain
from app.ingestion.contract import GOLDEN_TICKERS, ContractSuite, demote_in_chain

_INVALID_TICKER = "ZZZZZZ"


def _price_row(ticker: str = "AAPL") -> dict[str, Any]:
    return {
        "ticker": ticker,
        "date": datetime.now(tz=UTC).date().isoformat(),
        "open": 100.0,
        "high": 102.0,
        "low": 99.0,
        "close": 101.0,
        "adj_close": 100.8,
        "volume": 1_000_000,
    }


class StubProvider(DataProvider):
    """Provider with canned payloads for contract checks."""

    name = "stub"

    def __init__(
        self,
        payloads: dict[str, Any],
        *,
        fail_invalid_ticker: bool = True,
        name: str = "stub",
    ) -> None:
        self._payloads = payloads
        self._fail_invalid_ticker = fail_invalid_ticker
        self.name = name
        self.calls = 0

    async def get_prices(self, ticker: str) -> list[dict[str, Any]]:
        self.calls += 1
        if self._fail_invalid_ticker and ticker == _INVALID_TICKER:
            raise NoDataError(f"{self.name}: unknown ticker {ticker}")
        return self._payloads["prices"]


async def test_contract_suite_runs_all_domains() -> None:
    """Every claimed domain gets schema + failure-mode checks, all passing."""
    provider = StubProvider(payloads={"prices": [_price_row()]})
    suite = ContractSuite([provider], domains={"stub": ("prices",)})
    results = await suite.run()

    checks = {(r.domain, r.check) for r in results}
    assert checks == {("prices", "schema"), ("prices", "failure_mode")}
    assert all(r.passed for r in results), [r.detail for r in results if not r.passed]


async def test_empty_result_fails_schema_check() -> None:
    """A silently-empty result fails — providers must raise NoDataError (§5.3)."""
    provider = StubProvider(payloads={"prices": []})
    suite = ContractSuite([provider], domains={"stub": ("prices",)})
    results = await suite.run()

    schema = next(r for r in results if r.check == "schema")
    assert not schema.passed
    assert "empty" in schema.detail.lower()


async def test_schema_violation_fails_check() -> None:
    """A row missing required fields fails the schema check."""
    bad_row = _price_row()
    del bad_row["close"]
    provider = StubProvider(payloads={"prices": [bad_row]})
    suite = ContractSuite([provider], domains={"stub": ("prices",)})
    results = await suite.run()

    schema = next(r for r in results if r.check == "schema")
    assert not schema.passed
    assert "close" in schema.detail


async def test_silent_invalid_ticker_fails_failure_mode() -> None:
    """Returning data for an invalid ticker fails the failure-mode check."""
    provider = StubProvider(payloads={"prices": [_price_row()]}, fail_invalid_ticker=False)
    suite = ContractSuite([provider], domains={"stub": ("prices",)})
    results = await suite.run()

    failure_mode = next(r for r in results if r.check == "failure_mode")
    assert not failure_mode.passed


async def test_failing_provider_demoted_in_chain() -> None:
    """A provider failing its contract is demoted to the end of the chain."""
    good = StubProvider(payloads={"prices": [_price_row()]}, name="good")
    bad = StubProvider(payloads={"prices": []}, name="bad")
    chain = ProviderChain([bad, good])

    suite = ContractSuite([bad, good], domains={"bad": ("prices",), "good": ("prices",)})
    results = await suite.run()
    failed = suite.failed_providers(results)
    demote_in_chain(chain, failed)

    # Counters already include the suite's own calls — assert on the delta.
    bad_before, good_before = bad.calls, good.calls
    prices = await chain.get_prices("AAPL")
    assert prices[0]["ticker"] == "AAPL"
    assert bad.calls == bad_before
    assert good.calls == good_before + 1


def test_golden_tickers_cover_all_sectors() -> None:
    """10 golden tickers, unique, spanning sectors with ≥ 2 European names."""
    assert len(GOLDEN_TICKERS) == 10
    tickers = [g["ticker"] for g in GOLDEN_TICKERS]
    assert len(set(tickers)) == 10
    assert len({g["sector"] for g in GOLDEN_TICKERS}) >= 5
    european = [g for g in GOLDEN_TICKERS if g["region"] == "EU"]
    assert len(european) >= 2
    assert all(g["currency"] != "USD" for g in european)


async def test_freshness_check_flags_stale_prices() -> None:
    """With freshness enabled, prices older than ~1 trading day fail."""
    stale_row = _price_row()
    stale_row["date"] = (datetime.now(tz=UTC) - timedelta(days=10)).date().isoformat()
    provider = StubProvider(payloads={"prices": [stale_row]})
    suite = ContractSuite([provider], domains={"stub": ("prices",)}, check_freshness=True)
    results = await suite.run()

    freshness = [r for r in results if r.check == "freshness"]
    assert freshness and not freshness[0].passed


async def test_unclaimed_domain_skipped() -> None:
    """Domains a provider does not claim are not checked."""
    provider = StubProvider(payloads={"prices": [_price_row()]})
    suite = ContractSuite([provider], domains={"stub": ()})
    results = await suite.run()
    assert results == []


async def test_invalid_ticker_error_counts_as_pass() -> None:
    """A typed error for the invalid ticker satisfies the failure-mode check."""
    provider = StubProvider(payloads={"prices": [_price_row()]})
    suite = ContractSuite([provider], domains={"stub": ("prices",)})
    results = await suite.run()
    failure_mode = next(r for r in results if r.check == "failure_mode")
    assert failure_mode.passed
