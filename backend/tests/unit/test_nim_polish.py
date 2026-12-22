"""NVIDIA NIM narrative-polish tests (P6.2, design §7.4).

The NIM client is strictly optional: ``NARRATIVE_LLM_ENABLED`` (default
off) gates every network call. With the flag off, zero network calls
happen and the rule-based text is returned verbatim. With the flag on,
any failure (429, timeout, schema violation) falls back to the
rule-based text — the polish is never load-bearing. The API key comes
from the environment only, never code.
"""

from __future__ import annotations

import asyncio
from typing import Any

from app.core.config import Settings
from app.nlp.nim_polish import (
    POLISH_LABEL,
    NimPolisher,
    polish_narrative,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _payload() -> dict[str, Any]:
    """A minimal narrative payload (same shape as P6.1)."""
    return {
        "ticker": "AAPL",
        "name": "Apple",
        "composite": {"score": 72.5, "grade": "B", "rank": 3, "rank_change": -2},
        "pillars": {"quality": 85.0},
        "graham": None,
        "sentiment_snapshot": {
            "recency_weighted": 0.2,
            "risk_flag": False,
            "low_coverage": False,
            "coverage_count": 12,
        },
        "model_votes": [],
        "upcoming_earnings": [],
    }


def _rule_based() -> dict[str, Any]:
    """The rule-based narrative the polisher receives."""
    from app.nlp.narrative import build_narrative

    return build_narrative(_payload())


def _settings(*, enabled: bool, api_key: str | None = None) -> Settings:
    """Settings with the NIM flag set (no env file interference)."""
    return Settings(
        database_url="postgresql+asyncpg://user:pass@localhost/db",
        narrative_llm_enabled=enabled,
        nim_api_key=api_key,
        cors_origins=["http://localhost:5173"],
    )


class StubNimClient:
    """A stub NIM client with configurable behavior."""

    def __init__(self, *, result: dict[str, Any] | None = None, error: Exception | None = None):
        self.calls = 0
        self._result = result
        self._error = error

    async def complete(self, prompt: str) -> dict[str, Any]:
        self.calls += 1
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return self._result


def _polish(client: StubNimClient, *, enabled: bool, api_key: str | None = "k") -> dict[str, Any]:
    """Run the polisher synchronously with a stub client."""
    return asyncio.run(
        polish_narrative(
            _rule_based(),
            _payload(),
            settings=_settings(enabled=enabled, api_key=api_key),
            client=client,
        )
    )


# ---------------------------------------------------------------------------
# Flag gating
# ---------------------------------------------------------------------------


def test_disabled_by_default() -> None:
    """The flag defaults to off (design §7.4)."""
    settings = Settings(
        database_url="postgresql+asyncpg://user:pass@localhost/db",
        cors_origins=["http://localhost:5173"],
    )
    assert settings.narrative_llm_enabled is False


def test_flag_off_returns_rule_based_text() -> None:
    """With the flag off, the rule-based text is returned verbatim."""
    client = StubNimClient(result={"short_term": "polished"})
    result = _polish(client, enabled=False)
    assert result == _rule_based()
    assert client.calls == 0  # zero network calls with the flag off


def test_flag_off_zero_network_calls_asserted() -> None:
    """The polisher never constructs a client when the flag is off."""
    polisher = NimPolisher(_settings(enabled=False))
    assert polisher._client is None  # lazy: no client, no network


# ---------------------------------------------------------------------------
# Fallback paths (flag on)
# ---------------------------------------------------------------------------


def test_429_falls_back_to_rule_based() -> None:
    """A rate-limited NIM call falls back to the rule-based text."""
    client = StubNimClient(error=RuntimeError("HTTP 429 rate limited"))
    result = _polish(client, enabled=True)
    assert result == _rule_based()


def test_timeout_falls_back_to_rule_based() -> None:
    """A timeout falls back to the rule-based text."""
    client = StubNimClient(error=TimeoutError("request timed out"))
    result = _polish(client, enabled=True)
    assert result == _rule_based()


def test_schema_violation_falls_back() -> None:
    """A NIM response missing required fields falls back."""
    client = StubNimClient(result={"unexpected": "shape"})
    result = _polish(client, enabled=True)
    assert result == _rule_based()


def test_ungrounded_polish_falls_back() -> None:
    """A NIM response carrying numbers absent from the payload falls back."""
    client = StubNimClient(
        result={
            "short_term": "The score is 99.7 today.",
            "long_term": "x",
            "strengths": [],
            "risks": [],
        }
    )
    result = _polish(client, enabled=True)
    assert result == _rule_based()


def test_banned_phrase_in_polish_falls_back() -> None:
    """A NIM response with prediction/advice phrasing falls back."""
    client = StubNimClient(
        result={
            "short_term": "The stock will rise after earnings.",
            "long_term": "x",
            "strengths": [],
            "risks": [],
        }
    )
    result = _polish(client, enabled=True)
    assert result == _rule_based()


def test_valid_polish_applied_with_label() -> None:
    """A valid, grounded polish is applied and carries the AI label."""
    client = StubNimClient(
        result={
            "short_term": "Apple reports earnings soon; recent news sentiment is positive.",
            "long_term": "The composite score is 72.5 (grade B).",
            "strengths": ["Quality metrics score 85."],
            "risks": [],
        }
    )
    result = _polish(client, enabled=True)
    assert result["short_term"].startswith("Apple reports earnings soon")
    assert result["polish_label"] == POLISH_LABEL
    assert "not financial advice" in POLISH_LABEL.lower()


def test_missing_key_falls_back_even_when_enabled() -> None:
    """Flag on but no API key → rule-based text (no anonymous calls)."""
    client = StubNimClient(result={"short_term": "x"})
    result = _polish(client, enabled=True, api_key=None)
    assert result == _rule_based()
    assert client.calls == 0


def test_key_from_env_only() -> None:
    """The key is a Settings field sourced from the environment — never hardcoded."""
    settings = _settings(enabled=True, api_key="from-env")
    assert settings.nim_api_key is not None
    assert settings.nim_api_key.get_secret_value() == "from-env"
