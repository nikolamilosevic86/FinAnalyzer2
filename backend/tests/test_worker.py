"""Worker entry-point tests (P1.5 review fix).

The worker builds APScheduler triggers from the registry's cron strings —
a malformed conversion must fail loudly in tests, not at production start.
"""

from __future__ import annotations

import pytest
from app.core.scheduler import build_registry
from app.worker import _to_apscheduler_cron
from apscheduler.triggers.cron import CronTrigger


def test_all_registry_crons_are_valid_apscheduler_triggers() -> None:
    """Every registered cron builds a real CronTrigger (5-field form)."""
    registry = build_registry()
    for spec in registry.all_specs():
        trigger = CronTrigger.from_crontab(_to_apscheduler_cron(spec.cron))
        assert trigger is not None, spec.name


def test_to_apscheduler_cron_passes_5_field_through() -> None:
    """A 5-field cron passes through unchanged."""
    assert _to_apscheduler_cron("30 22 * * 1-5") == "30 22 * * 1-5"


def test_to_apscheduler_cron_rejects_wrong_field_count() -> None:
    """A non-5-field cron raises ValueError (fail loud, not at 22:30)."""
    with pytest.raises(ValueError, match="5 fields"):
        _to_apscheduler_cron("0 30 22 * * 1-5")
