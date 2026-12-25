"""ML gate state: user settings + latest training report decide if the model is used."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from app.db.models import Company, MlTrainingRun, ModelOutput
from app.ml.settings import MlSettings, load_gate_state, save_settings
from app.scoring.job import _ml_probabilities
from sqlalchemy.ext.asyncio import AsyncSession


def _run(status: str, *, passed: bool, auc: float | None = 0.7) -> MlTrainingRun:
    return MlTrainingRun(
        trained_at=datetime(2026, 12, 25, tzinfo=UTC),
        as_of=date(2026, 12, 25),
        status=status,
        passed_gate=passed,
        model_name="random_forest",
        model_version="random_forest-x",
        mean_auc=auc,
        rows_train=100,
        tickers_scored=3,
        reason=None,
        report_json={"folds": [], "feature_importance": []},
    )


async def test_defaults_enable_the_model_without_override(db_session: AsyncSession) -> None:
    state = await load_gate_state(db_session)

    assert state.settings == MlSettings(enabled=True, override_gate=False)
    assert state.run is None
    assert state.in_use is True  # legacy outputs without a report stay usable


async def test_settings_round_trip(db_session: AsyncSession) -> None:
    await save_settings(db_session, MlSettings(enabled=False, override_gate=True))

    state = await load_gate_state(db_session)

    assert state.settings == MlSettings(enabled=False, override_gate=True)


@pytest.mark.parametrize(
    ("status", "passed", "enabled", "override", "in_use"),
    [
        ("ok", True, True, False, True),
        ("ok", True, False, False, False),
        ("below_gate", False, True, False, False),
        ("below_gate", False, True, True, True),
        ("below_gate", False, False, True, False),
        ("skipped", False, True, True, False),
    ],
)
async def test_in_use_follows_gate_and_user_choice(
    db_session: AsyncSession, status: str, passed: bool, enabled: bool, override: bool, in_use: bool
) -> None:
    db_session.add(_run(status, passed=passed))
    await save_settings(db_session, MlSettings(enabled=enabled, override_gate=override))

    state = await load_gate_state(db_session)

    assert state.in_use is in_use
    assert state.reason  # always explains itself


async def test_latest_run_wins(db_session: AsyncSession) -> None:
    older = _run("below_gate", passed=False)
    older.trained_at = datetime(2026, 12, 1, tzinfo=UTC)
    db_session.add_all([older, _run("ok", passed=True)])
    await db_session.commit()

    state = await load_gate_state(db_session)

    assert state.run is not None and state.run.status == "ok"


async def _seed_output(session: AsyncSession) -> None:
    session.add(Company(ticker="AAA", name="AAA", currency="USD"))
    session.add(
        ModelOutput(
            ticker="AAA",
            model_name="random_forest",
            model_version="v",
            run_at=datetime(2026, 12, 25, tzinfo=UTC),
            probability=Decimal("0.7"),
            label="BUY",
            features_json={},
        )
    )
    await session.commit()


async def test_scoring_ignores_model_outputs_when_not_in_use(db_session: AsyncSession) -> None:
    await _seed_output(db_session)
    db_session.add(_run("below_gate", passed=False))
    await db_session.commit()

    assert await _ml_probabilities(db_session) == {}


async def test_scoring_uses_model_outputs_after_user_override(db_session: AsyncSession) -> None:
    await _seed_output(db_session)
    db_session.add(_run("below_gate", passed=False))
    await save_settings(db_session, MlSettings(enabled=True, override_gate=True))

    assert await _ml_probabilities(db_session) == {"AAA": {"random_forest": 0.7}}


async def test_scoring_ignores_predictions_of_an_older_model_version(
    db_session: AsyncSession,
) -> None:
    """A ticker the newest model could not score must not keep an older model's probability."""
    await _seed_output(db_session)
    db_session.add(Company(ticker="BBB", name="BBB", currency="USD"))
    db_session.add(
        ModelOutput(
            ticker="BBB",
            model_name="random_forest",
            model_version="newer",
            run_at=datetime(2026, 12, 26, tzinfo=UTC),
            probability=Decimal("0.4"),
            label="HOLD",
            features_json={},
        )
    )
    await db_session.commit()

    assert await _ml_probabilities(db_session) == {"BBB": {"random_forest": 0.4}}
