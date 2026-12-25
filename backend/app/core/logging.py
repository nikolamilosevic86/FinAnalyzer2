"""Structured logging configuration.

JSON logs via structlog. Security rule (working agreement §2): log identifiers,
never payloads — no secrets, no full provider responses, no PII.
"""

from __future__ import annotations

import logging
import sys

import structlog


def configure_logging(level: str = "INFO") -> None:
    """Configure structlog for JSON output on stdout.

    Args:
        level: Log level name (``DEBUG``, ``INFO``, ``WARNING``, ``ERROR``).
    """
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=level)
    # httpx/httpcore log every request URL at INFO; some free APIs (FRED) take the key
    # as a query parameter, so request lines would leak it.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping().get(level, logging.INFO)
        ),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Return a named structured logger.

    Args:
        name: Logger name, typically the module ``__name__``.

    Returns:
        A bound structlog logger emitting JSON lines.
    """
    return structlog.get_logger(name)  # type: ignore[no-any-return]
