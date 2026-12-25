"""Provider chain with fallback, health recording, and circuit breaker.

The chain tries providers in priority order (design §5.1). Per-provider
health is recorded for ``/admin/health`` and contract-test demotion (§5.1.2).
A circuit breaker skips a provider after repeated consecutive failures and
half-opens after a cooldown to probe recovery.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

from app.ingestion.base import DataProvider, NoDataError, ProviderError

_DEFAULT_FAILURE_THRESHOLD = 5
_DEFAULT_COOLDOWN_SECONDS = 60.0


class _ProviderState:
    """Mutable health state for one provider in the chain."""

    def __init__(self) -> None:
        self.consecutive_failures = 0
        self.last_failure_at: datetime | None = None
        self.last_success_at: datetime | None = None
        self.opened_at: datetime | None = None

    @property
    def status(self) -> str:
        if self.opened_at is not None:
            return "open"
        if self.consecutive_failures > 0:
            return "degraded"
        if self.last_success_at is not None:
            return "healthy"
        return "unknown"


class ProviderChain:
    """Tries providers in priority order; records health; breaks circuits.

    Args:
        providers: Providers in priority order (first = preferred).
        failure_threshold: Consecutive failures before the breaker opens.
        cooldown_seconds: Time after opening before a half-open probe.
    """

    name = "chain"

    def __init__(
        self,
        providers: list[DataProvider],
        failure_threshold: int = _DEFAULT_FAILURE_THRESHOLD,
        cooldown_seconds: float = _DEFAULT_COOLDOWN_SECONDS,
    ) -> None:
        if not providers:
            message = "ProviderChain requires at least one provider"
            raise ValueError(message)
        self._providers = providers
        self._threshold = failure_threshold
        self._cooldown = cooldown_seconds
        self._states: dict[str, _ProviderState] = {
            provider.name: _ProviderState() for provider in providers
        }

    def _is_open(self, state: _ProviderState) -> bool:
        """True when the breaker is open (or probing after cooldown)."""
        if state.opened_at is None:
            return False
        elapsed = (datetime.now(tz=UTC) - state.opened_at).total_seconds()
        if elapsed >= self._cooldown:
            # Half-open: allow one probe through.
            state.opened_at = None
            return False
        return True

    def _record_success(self, provider: DataProvider) -> None:
        state = self._states[provider.name]
        state.consecutive_failures = 0
        state.last_success_at = datetime.now(tz=UTC)
        state.opened_at = None

    def _record_failure(self, provider: DataProvider) -> None:
        state = self._states[provider.name]
        state.consecutive_failures += 1
        state.last_failure_at = datetime.now(tz=UTC)
        if state.consecutive_failures >= self._threshold:
            state.opened_at = datetime.now(tz=UTC)

    async def _call(self, method_name: str, args: tuple[Any, ...]) -> Any:
        """Invoke ``method_name`` on the first provider that succeeds."""
        last_error: ProviderError | None = None
        outage: ProviderError | None = None
        for provider in self._providers:
            state = self._states[provider.name]
            if self._is_open(state):
                continue
            try:
                method = getattr(provider, method_name)
                result = await method(*args)
            except NoDataError:
                # "No coverage / unknown ticker" is an answer, not an outage:
                # fall through to the next provider but leave the breaker alone,
                # otherwise a provider that simply lacks EU coverage is tripped
                # open and starved of the tickers it does cover.
                last_error = NoDataError(f"{provider.name}: no data for {args}")
                continue
            except ProviderError as exc:
                self._record_failure(provider)
                last_error = outage = exc
                continue
            self._record_success(provider)
            return result
        message = f"all providers failed for {method_name}{args}"
        # If any provider had an outage, the answer is not a definitive "no data":
        # surface the outage so callers retry instead of treating it as final.
        raise outage or last_error or ProviderError(message)

    # Typed wrappers: each casts the Any from _call to the domain's shape.

    async def get_universe(self) -> list[dict[str, Any]]:
        """Fetch the universe via the first healthy provider."""
        return cast("list[dict[str, Any]]", await self._call("get_universe", ()))

    async def get_prices(self, ticker: str, period: str = "1y") -> list[dict[str, Any]]:
        """Fetch daily prices (default one year) via the first healthy provider."""
        args = (ticker,) if period == "1y" else (ticker, period)
        return cast("list[dict[str, Any]]", await self._call("get_prices", args))

    async def get_fundamentals(self, ticker: str) -> dict[str, Any]:
        """Fetch fundamentals via the first healthy provider."""
        return cast("dict[str, Any]", await self._call("get_fundamentals", (ticker,)))

    async def get_statements(self, ticker: str) -> list[dict[str, Any]]:
        """Fetch statements via the first healthy provider."""
        return cast("list[dict[str, Any]]", await self._call("get_statements", (ticker,)))

    async def get_analyst_data(self, ticker: str) -> dict[str, Any]:
        """Fetch analyst data via the first healthy provider."""
        return cast("dict[str, Any]", await self._call("get_analyst_data", (ticker,)))

    async def get_news(self, ticker: str) -> list[dict[str, Any]]:
        """Fetch news via the first healthy provider."""
        return cast("list[dict[str, Any]]", await self._call("get_news", (ticker,)))

    async def get_officers(self, ticker: str) -> list[dict[str, Any]]:
        """Fetch officers via the first healthy provider."""
        return cast("list[dict[str, Any]]", await self._call("get_officers", (ticker,)))

    async def get_insider_tx(self, ticker: str) -> list[dict[str, Any]]:
        """Fetch insider transactions via the first healthy provider."""
        return cast("list[dict[str, Any]]", await self._call("get_insider_tx", (ticker,)))

    async def get_calendar(self, ticker: str) -> dict[str, Any]:
        """Fetch the earnings calendar via the first healthy provider."""
        return cast("dict[str, Any]", await self._call("get_calendar", (ticker,)))

    async def get_fx_rates(self, pairs: list[str]) -> dict[str, Any]:
        """Fetch FX rates via the first healthy provider."""
        return cast("dict[str, Any]", await self._call("get_fx_rates", (pairs,)))

    async def get_bond_yields(self, series: str) -> list[dict[str, Any]]:
        """Fetch bond yields via the first healthy provider."""
        return cast("list[dict[str, Any]]", await self._call("get_bond_yields", (series,)))

    async def get_peers(self, ticker: str) -> list[str]:
        """Fetch peers via the first healthy provider."""
        return cast("list[str]", await self._call("get_peers", (ticker,)))

    def health_status(self, provider_name: str) -> str:
        """Return the health status of one provider.

        Args:
            provider_name: The provider's ``name``.

        Returns:
            One of ``healthy``, ``degraded``, ``open``, ``unknown``.
        """
        return self._states[provider_name].status

    def demote(self, provider_names: list[str]) -> None:
        """Move the named providers to the end of the priority order.

        Used by the contract-test harness (§5.1.2): a provider failing its
        contract is tried last until it passes again.

        Args:
            provider_names: Names of providers to demote (unknown names are
                ignored).
        """
        demoted = [p for p in self._providers if p.name in set(provider_names)]
        if not demoted:
            return
        remaining = [p for p in self._providers if p.name not in set(provider_names)]
        self._providers = remaining + demoted

    def last_failure_at(self, provider_name: str) -> datetime | None:
        """Return the last failure timestamp for one provider, if any."""
        return self._states[provider_name].last_failure_at

    def last_success_at(self, provider_name: str) -> datetime | None:
        """Return the last success timestamp for one provider, if any."""
        return self._states[provider_name].last_success_at
