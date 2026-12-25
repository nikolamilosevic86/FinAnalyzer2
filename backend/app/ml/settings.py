"""ML model usage: the user's choice plus the latest training report decide if it counts.

The ML pillar reads stored ``model_output`` rows. Whether those rows are *used*
is decided here, at read time, so a user can switch the model on or off, or
accept a model that is below the quality gate, without retraining.

Rules (design §2.3 — an unskilled model must not silently move rankings):

- the user's switch ``enabled`` (default **on**) must be on;
- the latest trained model must have passed the AUC gate, unless the user
  explicitly set ``override_gate``;
- a database with outputs but no training report (written before reports
  existed) stays usable.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AppSetting, MlTrainingRun

SETTINGS_KEY = "ml"
_MODEL_STATUSES = ("ok", "below_gate")


@dataclass(frozen=True)
class MlSettings:
    """The user's ML choices.

    Attributes:
        enabled: Use the ML model in the ranking (default on).
        override_gate: Use the model even when it is below the quality gate.
    """

    enabled: bool = True
    override_gate: bool = False


@dataclass(frozen=True)
class GateState:
    """Whether the ML pillar is used right now, and why.

    Attributes:
        settings: The user's choices.
        run: The latest training attempt of any status (None = never trained).
        model_run: The latest attempt that produced a model (None = none yet).
        in_use: Whether stored model outputs feed the ranking.
        reason: Human-readable explanation, shown as-is in the UI.
    """

    settings: MlSettings
    run: MlTrainingRun | None
    model_run: MlTrainingRun | None
    in_use: bool
    reason: str


async def load_settings(session: AsyncSession) -> MlSettings:
    """The stored user settings (defaults when none were saved)."""
    row = await session.get(AppSetting, SETTINGS_KEY)
    value = row.value if row is not None else {}
    return MlSettings(
        enabled=bool(value.get("enabled", True)),
        override_gate=bool(value.get("override_gate", False)),
    )


async def save_settings(session: AsyncSession, settings: MlSettings) -> None:
    """Persist the user settings (committed)."""
    value = {"enabled": settings.enabled, "override_gate": settings.override_gate}
    row = await session.get(AppSetting, SETTINGS_KEY)
    if row is None:
        session.add(AppSetting(key=SETTINGS_KEY, value=value))
    else:
        row.value = value
    await session.commit()


async def _latest_run(session: AsyncSession, *, models_only: bool) -> MlTrainingRun | None:
    query = select(MlTrainingRun).order_by(MlTrainingRun.trained_at.desc(), MlTrainingRun.id.desc())
    if models_only:
        query = query.where(MlTrainingRun.status.in_(_MODEL_STATUSES))
    return (await session.execute(query.limit(1))).scalars().first()


def _decide(
    settings: MlSettings, run: MlTrainingRun | None, model: MlTrainingRun | None
) -> tuple[bool, str]:
    if not settings.enabled:
        return False, "Not used: you switched the ML model off."
    if model is None:
        if run is None:
            return True, "In use: model outputs from an earlier run (no quality report stored)."
        return False, f"Not used: no model has been trained yet ({run.reason or 'see report'})."
    if model.passed_gate:
        return True, "In use: the model passed the quality gate."
    if settings.override_gate:
        return True, "In use: you chose to use it although it is below the quality gate."
    return False, "Not used: the model is below the quality gate. Switch the override on to use it."


async def load_gate_state(session: AsyncSession) -> GateState:
    """Resolve whether the ML pillar is used, from settings + the latest reports."""
    settings = await load_settings(session)
    run = await _latest_run(session, models_only=False)
    model = await _latest_run(session, models_only=True)
    in_use, reason = _decide(settings, run, model)
    return GateState(settings=settings, run=run, model_run=model, in_use=in_use, reason=reason)
