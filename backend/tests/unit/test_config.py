"""Tests for core application settings (P0.3).

Settings must load from environment variables only, never from code, and must
enforce the security posture defined in design doc §7.5 (CORS locked to the
configured frontend origin, localhost binding by default).
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError


def test_settings_requires_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """DATABASE_URL is mandatory — the app must not silently fall back to a default."""
    from app.core.config import Settings

    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_settings_loads_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """All configuration comes from environment variables."""
    from app.core.config import Settings

    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/fin")
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.database_url.get_secret_value().startswith("postgresql+asyncpg://")


def test_cors_defaults_to_frontend_origin_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """CORS must default to the frontend origin only — never a wildcard."""
    from app.core.config import Settings

    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/fin")
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.cors_origins == ["http://localhost:5173"]
    assert "*" not in settings.cors_origins


def test_cors_wildcard_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    """A wildcard CORS origin must be rejected at startup, not at first request."""
    from app.core.config import Settings

    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/fin")
    monkeypatch.setenv("CORS_ORIGINS", "*")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_api_binds_localhost_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default host must be loopback — the API is single-user, localhost-bound."""
    from app.core.config import Settings

    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/fin")
    monkeypatch.delenv("API_HOST", raising=False)
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.api_host in ("127.0.0.1", "localhost")


def test_narrative_llm_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """The NVIDIA NIM polish flag is off unless explicitly enabled (design §7.4)."""
    from app.core.config import Settings

    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/fin")
    monkeypatch.delenv("NARRATIVE_LLM_ENABLED", raising=False)
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.narrative_llm_enabled is False


def test_provider_keys_are_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    """Free-tier providers work without keys; keys are optional secrets."""
    from app.core.config import Settings

    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/fin")
    monkeypatch.delenv("FINNHUB_API_KEY", raising=False)
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.finnhub_api_key is None
    assert settings.fred_api_key is None
