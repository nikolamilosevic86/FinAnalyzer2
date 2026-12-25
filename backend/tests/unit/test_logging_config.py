"""Logging configuration tests: secrets must never reach the logs."""

from __future__ import annotations

import logging

from app.core.logging import configure_logging


def test_http_client_request_lines_are_not_logged_at_info() -> None:
    """httpx logs full request URLs at INFO; FRED's API key travels in the URL."""
    configure_logging("INFO")

    # Set explicitly on the loggers: the root level may differ (pytest, uvicorn).
    assert logging.getLogger("httpx").level >= logging.WARNING
    assert logging.getLogger("httpcore").level >= logging.WARNING
