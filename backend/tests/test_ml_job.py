"""ML scoring job tests: stored history → trained model → ``model_output`` rows.

Seeds a synthetic universe with a learnable signal (names that are cheap on
the year-end P/E go up the next year) against a real SQLite in-memory
engine; no network, no mocks of the code under test.
"""

from __future__ import annotations

import math
import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from app.db.models import (
    Company,
    FundamentalsSnapshot,
    MlTrainingRun,
    ModelOutput,
    PriceDaily,
    Statement,
)
from app.ml import job as ml_job
from app.ml.features import FEATURE_COLUMNS
from app.ml.job import (
    ml_scoring_job,
)
from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

_AS_OF = date(2025, 12, 22)
_START = date(2019, 1, 1)
_SHARES = 1_000_000.0
_N_ESTIMATORS = 25


def _business_days(start: date, end: date) -> list[date]:
    days: list[date] = []
    day = start
    while day <= end:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def _price_path(
    rng: random.Random, days: list[date], anchors: dict[int, float], noise: float
) -> list[float]:
    """Log-linear interpolation between anchor indexes with small daily noise."""
    idx = sorted(anchors)
    path = [0.0] * len(days)
    for left, right in zip(idx, idx[1:], strict=False):
        lo, hi = math.log(anchors[left]), math.log(anchors[right])
        for i in range(left, right + 1):
            frac = (i - left) / (right - left)
            jitter = 0.0 if i in anchors else rng.uniform(-noise, noise)
            path[i] = math.exp(lo + (hi - lo) * frac + jitter)
    return path


async def _seed_universe(
    session: AsyncSession,
    *,
    n_tickers: int = 30,
    start: date = _START,
    signal: bool = True,
    seed: int = 7,
) -> None:
    """Seed prices, annual statements and a latest snapshot per ticker.

    The year-end P/E known at each feature date decides next year's return
    when ``signal`` is True (cheap → +30%, expensive → −10%).
    """
    rng = random.Random(seed)  # noqa: S311 - deterministic test data
    days = _business_days(_START, _AS_OF)
    year_end_idx = {y: max(i for i, d in enumerate(days) if d.year == y) for y in range(2019, 2026)}
    price_rows: list[dict[str, Any]] = []
    for n in range(n_tickers):
        ticker = f"T{n:02d}"
        session.add(
            Company(
                ticker=ticker,
                name=ticker,
                sector="Tech" if n % 2 else "Health",
                currency="USD",
                is_sp500=True,
            )
        )
        pes: dict[int, float] = {}
        anchors: dict[int, float] = {0: 100.0}
        year_prices: dict[int, float] = {}
        price = 100.0 * rng.uniform(0.9, 1.1)
        for year in range(2019, 2026):
            if year in year_end_idx and year_end_idx[year] < len(days):
                anchors[year_end_idx[year]] = price
                year_prices[year] = price
            cheap = rng.random() < 0.5
            pes[year] = rng.uniform(8, 18) if cheap else rng.uniform(24, 40)
            growth = (1.3 if cheap else 0.9) if signal else rng.choice([1.3, 0.9])
            price *= growth * (1 + rng.uniform(-0.03, 0.03))
        anchors[len(days) - 1] = year_prices[2025]
        path = _price_path(rng, days, anchors, noise=0.004)
        price_rows.extend(
            {
                "ticker": ticker,
                "date": day,
                "open": Decimal(str(round(p, 4))),
                "high": Decimal(str(round(p, 4))),
                "low": Decimal(str(round(p, 4))),
                "close": Decimal(str(round(p, 4))),
                "adj_close": Decimal(str(round(p, 4))),
                "volume": 1_000_000,
            }
            for day, p in zip(days, path, strict=True)
            if day >= start
        )
        await session.flush()
        for year in range(2018, 2025):
            eps = year_prices[year + 1] / pes[year + 1]
            filed = datetime(year + 1, 2, 20, tzinfo=UTC) if n % 2 == 0 else None
            session.add(
                Statement(
                    ticker=ticker,
                    period=f"FY{year}",
                    period_end=date(year, 12, 31),
                    stmt_type="income",
                    json_payload={
                        "values": {
                            "EarningsPerShareDiluted": eps,
                            "CommonStockSharesOutstanding": _SHARES,
                            "StockholdersEquity": eps * _SHARES * 8,
                            "Revenues": eps * _SHARES * 6,
                            "NetIncomeLoss": eps * _SHARES,
                        }
                    },
                    source="edgar",
                    filed_at=filed,
                )
            )
        last = year_prices[2025]
        eps_last = last / pes[2025]
        session.add(
            FundamentalsSnapshot(
                ticker=ticker,
                as_of=_AS_OF,
                json_payload={
                    "pe_ratio": pes[2025],
                    "pb_ratio": last / (eps_last * 8),
                    "ps_ratio": last / (eps_last * 6),
                    "market_cap": last * _SHARES,
                    "eps_ttm": eps_last,
                    "book_value": eps_last * 8,
                    "dividend_yield": 0.01,
                },
                source="yfinance",
            )
        )
    await session.flush()
    await session.execute(insert(PriceDaily), price_rows)
    await session.commit()


async def _count_outputs(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count()).select_from(ModelOutput)) or 0)


async def test_ml_job_scores_universe_on_learnable_signal(db_session: AsyncSession) -> None:
    await _seed_universe(db_session)

    result = await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    assert result["status"] == "ok", result
    assert result["reason"] is None
    assert result["tickers_scored"] == 30
    assert result["rows_train"] >= 100
    assert result["auc"] is not None and result["auc"] >= 0.65
    assert str(result["model_version"]).startswith("random_forest-")
    assert "20251222" in str(result["model_version"])
    outputs = (await db_session.execute(select(ModelOutput))).scalars().all()
    assert len(outputs) == 30
    for row in outputs:
        assert row.model_name == "random_forest"
        assert row.probability is not None and Decimal(0) <= row.probability <= Decimal(1)
        assert row.label in {"BUY", "HOLD", "AVOID"}
        assert row.model_version == result["model_version"]
        assert row.features_json is not None
        assert len(row.features_json["shap_top5"]) == 5
        assert row.features_json["feature_set_version"]


async def test_ml_job_ranks_cheap_names_above_expensive_ones(db_session: AsyncSession) -> None:
    await _seed_universe(db_session)
    await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    snapshots = {
        s.ticker: s.json_payload["pe_ratio"]
        for s in (await db_session.execute(select(FundamentalsSnapshot))).scalars()
    }
    probabilities = {
        o.ticker: float(o.probability or 0)
        for o in (await db_session.execute(select(ModelOutput))).scalars()
    }
    cheap = [probabilities[t] for t, pe in snapshots.items() if pe < 20]
    expensive = [probabilities[t] for t, pe in snapshots.items() if pe >= 20]
    assert sum(cheap) / len(cheap) > sum(expensive) / len(expensive)


async def test_ml_job_skips_with_reason_when_history_is_too_short(
    db_session: AsyncSession,
) -> None:
    await _seed_universe(db_session, start=date(2025, 1, 1))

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
    first = await _count_outputs(db_session)
    second_result = await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    assert second_result["status"] == "ok"
    assert first == 30
    assert await _count_outputs(db_session) == 30
    versions = set((await db_session.execute(select(ModelOutput.model_version))).scalars())
    assert versions == {second_result["model_version"]}


async def test_ml_job_below_gate_model_is_stored_but_flagged(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A below-gate model is still trained and reported; the gate applies at read time."""
    await _seed_universe(db_session)
    monkeypatch.setattr(ml_job, "should_register", lambda folds, *, incumbent_auc: False)

    result = await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    assert result["status"] == "below_gate"
    assert "AUC gate" in str(result["reason"])
    assert result["tickers_scored"] == 30
    assert await _count_outputs(db_session) == 30
    run = (await db_session.execute(select(MlTrainingRun))).scalar_one()
    assert run.status == "below_gate"
    assert run.passed_gate is False


async def test_ml_job_records_a_validation_report(db_session: AsyncSession) -> None:
    await _seed_universe(db_session)

    result = await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    run = (await db_session.execute(select(MlTrainingRun))).scalar_one()
    assert run.status == "ok" and run.passed_gate is True
    assert run.model_version == result["model_version"]
    assert float(run.mean_auc or 0) == pytest.approx(result["auc"])
    assert run.rows_train == result["rows_train"]
    assert run.tickers_scored == 30
    report = run.report_json or {}
    assert 0.0 < report["positive_rate"] < 1.0
    folds = report["folds"]
    assert folds and {"train_year", "test_year", "auc", "n_test"} <= set(folds[0])
    importance = report["feature_importance"]
    assert 1 <= len(importance) <= 10
    assert importance == sorted(importance, key=lambda i: i["importance"], reverse=True)
    assert importance[0]["feature"] in FEATURE_COLUMNS


async def test_ml_job_skipped_run_is_recorded_with_its_reason(db_session: AsyncSession) -> None:
    await _seed_universe(db_session, start=date(2025, 1, 1))

    await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    run = (await db_session.execute(select(MlTrainingRun))).scalar_one()
    assert run.status == "skipped"
    assert run.reason
    assert await _count_outputs(db_session) == 0


async def test_ml_job_skip_keeps_previous_outputs(db_session: AsyncSession) -> None:
    await _seed_universe(db_session)
    await ml_scoring_job(db_session, as_of=_AS_OF, n_estimators=_N_ESTIMATORS)

    await ml_scoring_job(db_session, as_of=date(2026, 12, 24), n_estimators=_N_ESTIMATORS)

    assert await _count_outputs(db_session) >= 30


async def test_ml_training_covers_only_the_selected_scope(db_session: AsyncSession) -> None:
    from app.db.models import Company
    from app.ml.job import _load_histories
    from app.universe import save_scope

    await _seed_universe(db_session)
    db_session.add(Company(ticker="OUTSIDER", name="Outside every index", currency="USD"))
    await db_session.commit()
    outsider_prices = [
        PriceDaily(
            ticker="OUTSIDER",
            date=date(2025, 1, 2),
            open=10,
            high=10,
            low=10,
            close=10,
            adj_close=10,
            volume=1,
        )
    ]
    db_session.add_all(outsider_prices)
    await db_session.commit()

    core = {h.ticker for h in await _load_histories(db_session)}
    await save_scope(db_session, "full")
    full = {h.ticker for h in await _load_histories(db_session)}

    assert "OUTSIDER" not in core
    assert "OUTSIDER" in full
