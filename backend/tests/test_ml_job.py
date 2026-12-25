"""ML scoring job tests (features-v2): clean history → walk-forward model → outputs.

Seeds a synthetic universe on a real SQLite engine: monthly prices, first-reported
facts and S&P 500 entry dates. Cheap names (low P/E on the latest filing) gain 30%
over the following year; expensive names lose 10%. No network, no mocks of the code
under test.
"""

from __future__ import annotations

import random
from datetime import date
from decimal import Decimal

import pytest
from app.db.models import Company, MlFundamental, MlPriceMonthly, MlTrainingRun, ModelOutput
from app.ml import job as ml_job
from app.ml.features import FEATURE_COLUMNS, FEATURE_SET_VERSION
from app.ml.job import ml_scoring_job
from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

_AS_OF = date(2025, 12, 22)
_FIRST_YEAR = 2010
_SHARES = 1_000_000.0
_N_ESTIMATORS = 25
_N_TICKERS = 30


async def _seed_universe(
    session: AsyncSession,
    *,
    first_year: int = _FIRST_YEAR,
    signal: bool = True,
    added: date | None = date(2000, 1, 1),
    seed: int = 7,
) -> None:
    """Monthly bars from ``first_year`` to Dec 2025 plus a 10-K filed every January."""
    rng = random.Random(seed)  # noqa: S311 - deterministic test data
    bars: list[dict[str, object]] = []
    facts: list[dict[str, object]] = []
    for n in range(_N_TICKERS):
        ticker = f"T{n:02d}"
        session.add(
            Company(
                ticker=ticker,
                name=ticker,
                sector="Tech",
                currency="USD",
                is_sp500=True,
                sp500_added=added,
            )
        )
        price = 100.0 * rng.uniform(0.9, 1.1)
        for year in range(first_year, 2026):
            cheap = rng.random() < 0.5
            pe = rng.uniform(8, 14) if cheap else rng.uniform(28, 40)
            growth = (1.3 if cheap else 0.9) if signal else rng.choice([1.3, 0.9])
            facts.extend(
                {
                    "ticker": ticker,
                    "concept": concept,
                    "period_end": date(year - 1, 12, 31),
                    "value": value,
                    "filed_on": date(year, 1, 20),
                }
                for concept, value in (
                    ("net_income", price * _SHARES / pe),
                    ("revenue", price * _SHARES / pe * 6),
                    ("equity", price * _SHARES / pe * 8),
                    ("assets", price * _SHARES / pe * 20),
                    ("wavg_shares", _SHARES),
                )
            )
            for month in range(1, 13):
                # Noise: a fresh growth rate each month, so neither P/E nor momentum helps.
                step = growth if signal else rng.choice([1.3, 0.9])
                price *= step ** (1 / 12) * (1 + rng.uniform(-0.01, 0.01))
                bars.append(
                    {
                        "ticker": ticker,
                        "month": date(year, month, 1),
                        "close": round(price, 4),
                        "adj_close": round(price, 4),
                        "high": round(price * 1.02, 4),
                        "dividend": 0.0,
                    }
                )
    await session.flush()
    await session.execute(insert(MlPriceMonthly), bars)
    await session.execute(insert(MlFundamental), facts)
    await session.commit()


async def _count_outputs(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count()).select_from(ModelOutput)) or 0)


async def test_ml_job_scores_universe_on_learnable_signal(db_session: AsyncSession) -> None:
    await _seed_universe(db_session)

    result = await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    assert result["status"] == "ok", result
    assert result["reason"] is None
    assert result["tickers_scored"] == _N_TICKERS
    assert result["rows_train"] > 3_000  # monthly rows, not one per year
    assert result["auc"] is not None and result["auc"] >= 0.6
    assert "20251222" in str(result["model_version"])
    outputs = (await db_session.execute(select(ModelOutput))).scalars().all()
    assert len(outputs) == _N_TICKERS
    for row in outputs:
        assert row.probability is not None and Decimal(0) <= row.probability <= Decimal(1)
        assert row.label in {"BUY", "HOLD", "AVOID"}
        assert row.features_json is not None
        assert len(row.features_json["shap_top5"]) == 5
        assert row.features_json["feature_set_version"] == FEATURE_SET_VERSION
        assert row.features_json["feature_date"] == "2025-12-22"


async def test_ml_job_ranks_cheap_names_above_expensive_ones(db_session: AsyncSession) -> None:
    await _seed_universe(db_session)
    await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    net_income = dict(
        (
            await db_session.execute(
                select(MlFundamental.ticker, MlFundamental.value).where(
                    MlFundamental.concept == "net_income",
                    MlFundamental.period_end == date(2024, 12, 31),
                )
            )
        ).all()
    )
    prices = dict(
        (
            await db_session.execute(
                select(MlPriceMonthly.ticker, MlPriceMonthly.close).where(
                    MlPriceMonthly.month == date(2025, 1, 1)
                )
            )
        ).all()
    )
    probabilities = {
        o.ticker: float(o.probability or 0)
        for o in (await db_session.execute(select(ModelOutput))).scalars()
    }
    pe = {t: float(prices[t]) * _SHARES / float(net_income[t]) for t in probabilities}
    cheap = [probabilities[t] for t, v in pe.items() if v < 20]
    expensive = [probabilities[t] for t, v in pe.items() if v >= 20]
    assert sum(cheap) / len(cheap) > sum(expensive) / len(expensive)


async def test_ml_job_trains_only_on_point_in_time_index_members(
    db_session: AsyncSession,
) -> None:
    """Companies that joined the S&P 500 later must not teach the model (survivorship)."""
    await _seed_universe(db_session, added=date(2030, 1, 1))

    result = await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    assert result["status"] == "skipped"
    assert "labelled" in str(result["reason"])
    assert result["rows_train"] == 0


async def test_ml_job_skips_with_reason_when_history_is_too_short(
    db_session: AsyncSession,
) -> None:
    await _seed_universe(db_session, first_year=2022)

    result = await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    assert result["status"] == "skipped"
    assert result["reason"]
    assert result["tickers_scored"] == 0
    assert result["model_version"] is None
    assert await _count_outputs(db_session) == 0


async def test_ml_job_skips_on_empty_universe(db_session: AsyncSession) -> None:
    result = await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    assert result["status"] == "skipped"
    assert result["reason"]
    assert await _count_outputs(db_session) == 0


async def test_ml_job_rerun_same_day_replaces_rows(db_session: AsyncSession) -> None:
    await _seed_universe(db_session)

    await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)
    second = await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    assert second["status"] == "ok"
    assert await _count_outputs(db_session) == _N_TICKERS
    versions = set((await db_session.execute(select(ModelOutput.model_version))).scalars())
    assert versions == {second["model_version"]}


async def test_ml_job_below_gate_model_is_stored_but_flagged(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A below-gate model is still trained and reported; the gate applies at read time."""
    await _seed_universe(db_session)
    monkeypatch.setattr(ml_job, "should_register", lambda folds, *, incumbent_auc: False)

    result = await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    assert result["status"] == "below_gate"
    assert "quality gate" in str(result["reason"])
    assert await _count_outputs(db_session) == _N_TICKERS
    run = (await db_session.execute(select(MlTrainingRun))).scalar_one()
    assert run.status == "below_gate"
    assert run.passed_gate is False


async def test_ml_job_on_noise_does_not_pass_the_gate(db_session: AsyncSession) -> None:
    await _seed_universe(db_session, signal=False)

    result = await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    assert result["status"] == "below_gate"


async def test_ml_job_records_a_validation_report(db_session: AsyncSession) -> None:
    await _seed_universe(db_session)

    result = await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    run = (await db_session.execute(select(MlTrainingRun))).scalar_one()
    assert run.status == "ok" and run.passed_gate is True
    assert float(run.mean_auc or 0) == pytest.approx(result["auc"])
    report = run.report_json or {}
    assert 0.0 < report["positive_rate"] < 1.0
    assert report["gate"] == {"min_mean_auc": 0.53, "min_win_share": 0.7, "min_mean_spread": 0.0}
    assert 0.7 <= report["win_share"] <= 1.0
    assert report["mean_spread"] > 0
    assert report["label_definition"] == "1-year total return ≥ 10%"
    assert "point-in-time" in report["training_population"]
    assert report["feature_set_version"] == FEATURE_SET_VERSION
    assert report["feature_count"] == len(FEATURE_COLUMNS)
    folds = report["folds"]
    # Rows start after a year of price history; 3 training years, then the 12-month embargo.
    assert folds[0]["test_year"] == _FIRST_YEAR + 5
    assert {"auc", "top_bottom_spread", "months", "n_train", "n_test"} <= set(folds[0])
    importance = report["feature_importance"]
    assert 1 <= len(importance) <= 10
    assert importance == sorted(importance, key=lambda i: i["importance"], reverse=True)
    assert importance[0]["feature"] in FEATURE_COLUMNS


async def test_ml_job_skip_keeps_previous_outputs(db_session: AsyncSession) -> None:
    await _seed_universe(db_session)
    await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)
    await db_session.execute(MlPriceMonthly.__table__.delete())
    await db_session.commit()

    result = await ml_scoring_job(db_session, as_of=date(2026, 12, 24), n_estimators=_N_ESTIMATORS)

    assert result["status"] == "skipped"
    assert await _count_outputs(db_session) == _N_TICKERS


async def test_stale_tickers_are_not_scored(db_session: AsyncSession) -> None:
    """A ticker whose newest price is months old gets no score (N/A), not a stale one."""
    await _seed_universe(db_session)
    await db_session.execute(
        MlPriceMonthly.__table__.delete().where(
            MlPriceMonthly.ticker == "T00", MlPriceMonthly.month >= date(2025, 6, 1)
        )
    )
    await db_session.commit()

    result = await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    assert result["tickers_scored"] == _N_TICKERS - 1


async def test_ml_training_covers_only_the_selected_scope(db_session: AsyncSession) -> None:
    from app.ml.job import _scope_tickers
    from app.universe import save_scope

    await _seed_universe(db_session)
    db_session.add(Company(ticker="OUTSIDER", name="Outside every index", currency="USD"))
    await db_session.commit()

    core = set(await _scope_tickers(db_session))
    await save_scope(db_session, "full")
    full = set(await _scope_tickers(db_session))

    assert "OUTSIDER" not in core
    assert "OUTSIDER" in full
