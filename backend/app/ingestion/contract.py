"""Contract-test harness (design §5.1.2).

Verifies that each provider honors its contract for the domains it claims:

1. **Schema** — returned rows match the domain's required fields and are
   non-empty (catches silent field renames and the yfinance #3119
   silently-empty failure mode).
2. **Failure mode** — a deliberately invalid ticker raises a *typed* error
   (:class:`NoDataError`/:class:`ProviderError`), never returns fake data
   and never a bare exception.
3. **Freshness** (optional) — latest price date is recent (≤ ~1 trading day).

A provider failing its suite is demoted to the end of the
:class:`~app.ingestion.chain.ProviderChain` priority order via
:func:`demote_in_chain` and flagged for ``/admin/health`` (P1.7).

In CI the suite runs against fixture-backed providers; the live CLI path
(``python -m app.ingestion.contract --live``) is scheduled, never per-commit.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.ingestion.base import DataProvider, NoDataError, ProviderError
from app.ingestion.chain import ProviderChain

# Golden-ticker set (design §5.1.2): 10 names across sectors, ≥ 2 European
# to exercise the EU provider paths (§5.1.5).
GOLDEN_TICKERS: list[dict[str, str]] = [
    {"ticker": "AAPL", "sector": "Technology", "region": "US", "currency": "USD"},
    {"ticker": "JPM", "sector": "Financials", "region": "US", "currency": "USD"},
    {"ticker": "XOM", "sector": "Energy", "region": "US", "currency": "USD"},
    {"ticker": "UNH", "sector": "Healthcare", "region": "US", "currency": "USD"},
    {"ticker": "WMT", "sector": "Consumer Staples", "region": "US", "currency": "USD"},
    {"ticker": "BA", "sector": "Industrials", "region": "US", "currency": "USD"},
    {"ticker": "NEE", "sector": "Utilities", "region": "US", "currency": "USD"},
    {"ticker": "ASML", "sector": "Technology", "region": "EU", "currency": "EUR"},
    {"ticker": "SAP", "sector": "Technology", "region": "EU", "currency": "EUR"},
    {"ticker": "MC.PA", "sector": "Consumer Discretionary", "region": "EU", "currency": "EUR"},
]

# Required fields per domain (provider payload schemas, design §5.1).
_DOMAIN_SCHEMAS: dict[str, tuple[str, ...]] = {
    "universe": ("ticker", "name", "currency"),
    "prices": ("ticker", "date", "close", "volume"),
    "fundamentals": ("ticker", "currency"),
    "statements": ("ticker", "concept", "period_end", "value", "filed_at"),
    "analyst_data": ("ticker", "distribution"),
    "news": ("news_id", "ticker", "published_at", "title", "url"),
    "officers": ("name",),
    "insider_tx": ("ticker", "person", "tx_type"),
    "calendar": ("ticker",),
    "fx_rates": (),
    "bond_yields": ("date", "value"),
    "peers": (),
}

# Domains returning a list vs a dict/scalar payload.
_LIST_DOMAINS = frozenset(
    {
        "universe",
        "prices",
        "statements",
        "news",
        "officers",
        "insider_tx",
        "bond_yields",
        "peers",
    }
)

_INVALID_TICKER = "ZZZZZZ"
# Freshness: latest price ≤ ~1 trading day old (§5.1.2 rule 3).
_MAX_PRICE_AGE_DAYS = 4

# Method name per domain on DataProvider.
_DOMAIN_METHODS: dict[str, str] = {
    "universe": "get_universe",
    "prices": "get_prices",
    "fundamentals": "get_fundamentals",
    "statements": "get_statements",
    "analyst_data": "get_analyst_data",
    "news": "get_news",
    "officers": "get_officers",
    "insider_tx": "get_insider_tx",
    "calendar": "get_calendar",
    "fx_rates": "get_fx_rates",
    "bond_yields": "get_bond_yields",
    "peers": "get_peers",
}


@dataclass(frozen=True)
class ContractResult:
    """Outcome of one contract check for one provider/domain."""

    provider: str
    domain: str
    check: str  # "schema" | "failure_mode" | "freshness"
    passed: bool
    detail: str


class ContractSuite:
    """Runs contract checks for a set of providers over claimed domains.

    Args:
        providers: Providers to verify.
        domains: Mapping of provider name → claimed domain names.
        check_freshness: Also run the freshness check (live runs only —
            fixture data is static and would always be stale).
    """

    def __init__(
        self,
        providers: list[DataProvider],
        domains: dict[str, tuple[str, ...]],
        *,
        check_freshness: bool = False,
    ) -> None:
        self._providers = {p.name: p for p in providers}
        self._domains = domains
        self._check_freshness = check_freshness

    async def run(self) -> list[ContractResult]:
        """Run all checks; returns one result per check performed."""
        results: list[ContractResult] = []
        for name, claimed in self._domains.items():
            provider = self._providers[name]
            for domain in claimed:
                results.extend(await self._check_domain(provider, domain))
        return results

    async def _check_domain(self, provider: DataProvider, domain: str) -> list[ContractResult]:
        """Run schema + failure-mode (+ freshness) checks for one domain."""
        results: list[ContractResult] = []
        method = getattr(provider, _DOMAIN_METHODS[domain])

        # --- schema check -------------------------------------------------
        try:
            if domain == "universe":
                payload: Any = await method()
            elif domain == "fx_rates":
                payload = await method(["EURUSD"])
            elif domain == "bond_yields":
                payload = await method("AAA")
            else:
                payload = await method("AAPL")
        except ProviderError as exc:
            results.append(ContractResult(provider.name, domain, "schema", False, f"raised: {exc}"))
            return results

        results.append(self._schema_result(provider.name, domain, payload))
        if results[-1].passed and self._check_freshness and domain == "prices":
            results.append(self._freshness_result(provider.name, payload))

        # --- failure-mode check -------------------------------------------
        results.append(await self._failure_mode_result(provider, domain, method))
        return results

    def _schema_result(self, provider_name: str, domain: str, payload: Any) -> ContractResult:
        """Validate payload shape and required fields for ``domain``."""
        required = _DOMAIN_SCHEMAS[domain]
        if domain in _LIST_DOMAINS:
            if not isinstance(payload, list) or not payload:
                return ContractResult(
                    provider_name, domain, "schema", False, "empty or non-list payload"
                )
            rows = payload if domain != "peers" else []
            for row in rows:
                if not isinstance(row, dict):
                    return ContractResult(
                        provider_name, domain, "schema", False, "row is not a dict"
                    )
                missing = [field for field in required if field not in row]
                if missing:
                    return ContractResult(
                        provider_name,
                        domain,
                        "schema",
                        False,
                        f"missing fields: {missing}",
                    )
        else:
            if not isinstance(payload, dict) or not payload:
                return ContractResult(
                    provider_name, domain, "schema", False, "empty or non-dict payload"
                )
            missing = [field for field in required if field not in payload]
            if missing:
                return ContractResult(
                    provider_name, domain, "schema", False, f"missing fields: {missing}"
                )
        return ContractResult(provider_name, domain, "schema", True, "ok")

    def _freshness_result(
        self, provider_name: str, payload: list[dict[str, Any]]
    ) -> ContractResult:
        """Check the latest price date is within the freshness window."""
        dates = [str(row["date"]) for row in payload if row.get("date")]
        if not dates:
            return ContractResult(
                provider_name, "prices", "freshness", False, "no dates in payload"
            )
        latest = max(dates)
        latest_date = datetime.fromisoformat(str(latest)).date()
        age = (datetime.now(tz=UTC).date() - latest_date).days
        if age > _MAX_PRICE_AGE_DAYS:
            return ContractResult(
                provider_name,
                "prices",
                "freshness",
                False,
                f"latest price {latest} is {age} days old",
            )
        return ContractResult(provider_name, "prices", "freshness", True, "ok")

    async def _failure_mode_result(
        self, provider: DataProvider, domain: str, method: Any
    ) -> ContractResult:
        """An invalid ticker must raise a typed error, never return data."""
        try:
            if domain == "universe":
                await method()
            elif domain == "fx_rates":
                await method(["ZZZZZZ"])
            elif domain == "bond_yields":
                await method("NOPE")
            else:
                await method(_INVALID_TICKER)
        except (NoDataError, ProviderError):
            return ContractResult(provider.name, domain, "failure_mode", True, "ok")
        except Exception as exc:  # noqa: BLE001 — the point is to catch non-typed errors
            return ContractResult(
                provider.name,
                domain,
                "failure_mode",
                False,
                f"non-typed error: {type(exc).__name__}: {exc}",
            )
        return ContractResult(
            provider.name,
            domain,
            "failure_mode",
            False,
            "invalid ticker returned data instead of raising",
        )

    def failed_providers(self, results: list[ContractResult]) -> list[str]:
        """Return names of providers with at least one failed check."""
        failed = {r.provider for r in results if not r.passed}
        return sorted(failed)


def demote_in_chain(chain: ProviderChain, failed_providers: list[str]) -> None:
    """Demote failing providers to the end of the chain priority order.

    Args:
        chain: The live chain whose order is adjusted.
        failed_providers: Provider names that failed their contract suite.
    """
    chain.demote(failed_providers)


def _parse_args() -> argparse.Namespace:
    """Parse CLI arguments for the live contract runner."""
    parser = argparse.ArgumentParser(description="Run provider contract tests")
    parser.add_argument(
        "--live", action="store_true", help="run against live APIs (scheduled only)"
    )
    return parser.parse_args()


def main() -> None:
    """CLI entry point: ``python -m app.ingestion.contract --live``."""
    args = _parse_args()
    if not args.live:
        print("Refusing to hit live APIs without --live (CI uses fixtures).")
        raise SystemExit(2)
    # Live wiring (real providers + freshness) lands with P1.5 scheduler.
    raise SystemExit("Live contract run requires provider wiring (lands with P1.5).")


if __name__ == "__main__":
    main()
