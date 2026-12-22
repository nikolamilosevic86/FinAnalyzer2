"""Application settings.

All configuration is loaded from environment variables (12-factor); there are
no defaults for secrets. Security posture per design doc §7.5:

- CORS is locked to the configured frontend origin(s) — a wildcard is rejected
  at startup rather than at first request.
- The API binds to loopback by default (single-user, localhost-bound v1).
- Provider API keys are optional secrets: the free-tier stack works without
  them, and they are never logged or serialized.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_DEFAULT_FRONTEND_ORIGIN = "http://localhost:5173"


class Settings(BaseSettings):
    """Environment-driven application settings.

    Attributes:
        database_url: Async SQLAlchemy database URL (required).
        cors_origins: Allowed CORS origins; wildcard is rejected.
        api_host: Bind host; loopback by default.
        api_port: Bind port.
        narrative_llm_enabled: Feature flag for the optional NVIDIA NIM
            narrative polish (design §7.4); off by default.
        finnhub_api_key: Optional Finnhub token (free tier).
        fred_api_key: Optional FRED API key (AAA bond yields, design §6.6).
        log_level: Structured-log level.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: SecretStr = Field(description="Async SQLAlchemy database URL")
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default=[_DEFAULT_FRONTEND_ORIGIN],
        description="Allowed CORS origins; wildcard is rejected",
    )
    api_host: str = Field(default="127.0.0.1", description="Bind host (loopback default)")
    api_port: int = Field(default=8000, ge=1, le=65535, description="Bind port")
    narrative_llm_enabled: bool = Field(
        default=False,
        description="Enable optional NVIDIA NIM narrative polish (design §7.4)",
    )
    finnhub_api_key: SecretStr | None = Field(default=None, description="Finnhub token")
    fred_api_key: SecretStr | None = Field(default=None, description="FRED API key")
    nim_api_key: SecretStr | None = Field(
        default=None,
        description="NVIDIA NIM API key (only used when narrative_llm_enabled is on)",
    )
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = Field(
        default="INFO", description="Structured log level"
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_cors_origins(cls, value: object) -> object:
        """Accept a comma-separated string from env and split it into a list."""
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @model_validator(mode="after")
    def _reject_wildcard_cors(self) -> Settings:
        """Fail closed: a wildcard CORS origin is a configuration error."""
        if "*" in self.cors_origins:
            message = "CORS_ORIGINS must not contain '*'; list explicit origins only"
            raise ValueError(message)
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the cached application settings singleton."""
    return Settings()
