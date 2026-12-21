"""Tests for structured logging configuration."""

from __future__ import annotations

import json
import logging

import pytest
import structlog
from app.core.logging import configure_logging, get_logger


def test_configure_logging_emits_json(capsys: pytest.CaptureFixture[str]) -> None:
    """Log output is a single JSON line with level and event keys."""
    configure_logging("INFO")
    log = get_logger("test")
    log.info("test_event", ticker="NVDA")
    captured = capsys.readouterr().out.strip()
    parsed = json.loads(captured)
    assert parsed["event"] == "test_event"
    assert parsed["ticker"] == "NVDA"
    assert parsed["level"] == "info"


def test_configure_logging_respects_level(capsys: pytest.CaptureFixture[str]) -> None:
    """Messages below the configured level are not emitted."""
    configure_logging("WARNING")
    log = get_logger("test")
    log.info("should_not_appear")
    assert "should_not_appear" not in capsys.readouterr().out
    # Restore for other tests.
    configure_logging("INFO")


def test_get_logger_returns_bound_logger() -> None:
    """get_logger returns a structlog lazy-proxy bound logger."""
    log = get_logger("any")
    assert isinstance(log, structlog._config.BoundLoggerLazyProxy)


def test_log_level_name_roundtrip() -> None:
    """The level name used in configure_logging resolves via logging."""
    assert logging.getLevelName("INFO") == logging.INFO
