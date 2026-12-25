"""ML scoring job (features-v2): clean point-in-time history → validated model → outputs.

Reads only the database (the ML data stage of the pipeline downloads the history; see
:mod:`app.ml.history`):

1. Build monthly point-in-time panels for every ticker in the analysis scope, from
   2010 on (:func:`app.ml.features.build_ticker_panel`).
2. Training rows are rows with a complete 12-month forward return whose company was
   already an S&P 500 member on that date, built from first-reported facts.
3. Validate walk-forward by test year with a 12-month embargo
   (:func:`app.ml.train.walk_forward`), then apply the quality gate
   (:func:`app.ml.registry.gate_summary`).
4. Fit the final model on every training row and score the current month's row of
   each ticker whose latest price is recent.

A model below the gate is still stored and flagged (``below_gate``); whether it is
used is decided at read time (:mod:`app.ml.settings`). Too little history yields
``skipped``, writes nothing, and keeps the previous outputs.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import numpy as np
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import Company, MlTrainingRun, ModelOutput
from app.ml.features import (
    FEATURE_COLUMNS,
    FEATURE_SET_VERSION,
    PanelRow,
    TickerData,
    build_feature_matrix,
    build_ticker_panel,
)
from app.ml.history import load_ticker_data
from app.ml.infer import InferenceError, PredictionOutput, predict_batch
from app.ml.registry import (
    AUC_GATE,
    MIN_MEAN_SPREAD,
    MIN_WIN_SHARE,
    ModelArtifact,
    gate_summary,
    should_register,
)
from app.ml.train import FoldResult, TrainError, is_positive, make_model, walk_forward
from app.universe import load_scope, scope_filter

logger = get_logger(__name__)

MODEL_NAME = "random_forest"
# First month of the training panel (EDGAR XBRL coverage is broad from 2010).
PANEL_START = date(2010, 1, 1)
# Distinct training years before the first test year.
_MIN_TRAIN_YEARS = 3
# Minimum labelled training rows to train at all.
_MIN_TRAIN_ROWS = 500
# A ticker is scored only if its newest bar is at most this old (days).
_MAX_SCORE_STALENESS_DAYS = 45
# Trees per walk-forward fold (the final model uses ``n_estimators``).
_FOLD_ESTIMATORS = 150
# Feature importances kept in the report.
_TOP_FEATURES = 10
LABEL_DEFINITION = "1-year total return ≥ 10%"
TRAINING_POPULATION = (
    "S&P 500 members at each month-end (point-in-time), monthly snapshots since 2010, "
    "first-reported SEC filings only"
)


@dataclass(frozen=True)
class _Outcome:
    """Result of the CPU-bound train/score pipeline."""

    status: str
    reason: str | None
    rows_train: int
    auc: float | None = None
    artifact: ModelArtifact | None = None
    predictions: list[PredictionOutput] = field(default_factory=list)
    as_of_by_ticker: dict[str, date] = field(default_factory=dict)
    passed_gate: bool = False
    report: dict[str, Any] = field(default_factory=dict)


def _skipped(reason: str, rows_train: int = 0) -> _Outcome:
    return _Outcome(status="skipped", reason=reason, rows_train=rows_train)


def _to_array(rows: list[PanelRow]) -> np.ndarray:
    """Panel rows → float matrix with missing values as NaN (never 0)."""
    return np.array(
        [
            [np.nan if (v := row.features.get(c)) is None else v for c in FEATURE_COLUMNS]
            for row in rows
        ],
        dtype=np.float64,
    )


def _report(
    model: Any, y: np.ndarray, folds: list[FoldResult], summary: dict[str, Any]
) -> dict[str, Any]:
    """JSON validation report: gate criteria, per-year metrics, top feature importances."""
    importances = sorted(
        zip(FEATURE_COLUMNS, (float(v) for v in model.feature_importances_), strict=True),
        key=lambda pair: pair[1],
        reverse=True,
    )[:_TOP_FEATURES]
    return {
        "positive_rate": float(np.mean(y)),
        "gate": {
            "min_mean_auc": AUC_GATE,
            "min_win_share": MIN_WIN_SHARE,
            "min_mean_spread": MIN_MEAN_SPREAD,
        },
        "win_share": summary["win_share"],
        "mean_spread": summary["mean_spread"],
        "label_definition": LABEL_DEFINITION,
        "training_population": TRAINING_POPULATION,
        "feature_set_version": FEATURE_SET_VERSION,
        "feature_count": len(FEATURE_COLUMNS),
        "folds": [
            {
                "train_year": f.metrics.train_year,
                "test_year": f.metrics.test_year,
                "auc": f.metrics.auc,
                "accuracy": f.metrics.accuracy,
                "precision": f.metrics.precision,
                "recall": f.metrics.recall,
                "n_train": f.metrics.n_train,
                "n_test": f.metrics.n_test,
                "top_bottom_spread": f.metrics.top_bottom_spread,
                "months": f.metrics.months,
            }
            for f in folds
        ],
        "feature_importance": [
            {"feature": name, "importance": value} for name, value in importances
        ],
    }


def _gate_reason(summary: dict[str, Any]) -> str:
    def fmt(value: float | None, pattern: str) -> str:
        return "n/a" if value is None else pattern.format(value)

    return (
        "model did not pass the quality gate ("
        f"mean AUC {fmt(summary['mean_auc'], '{:.3f}')} vs ≥ {AUC_GATE}; "
        f"years better than a coin flip {fmt(summary['win_share'], '{:.0%}')} "
        f"vs ≥ {MIN_WIN_SHARE:.0%}; "
        f"top-vs-bottom decile spread {fmt(summary['mean_spread'], '{:+.1%}')} vs > 0)"
    )


def _score_rows(
    data: list[TickerData], panels: dict[str, list[PanelRow]], as_of: date
) -> list[PanelRow]:
    """The newest row of each ticker whose latest bar is recent enough to score."""
    rows: list[PanelRow] = []
    for ticker_data in data:
        panel = panels.get(ticker_data.ticker) or []
        if not panel:
            continue
        latest = panel[-1]
        if (as_of - latest.as_of).days <= _MAX_SCORE_STALENESS_DAYS:
            rows.append(latest)
    return rows


def _run_pipeline(data: list[TickerData], as_of: date, n_estimators: int) -> _Outcome:
    """CPU-bound part: panels → walk-forward validation → gate → final fit → predictions."""
    panels = {d.ticker: build_ticker_panel(d, start=PANEL_START, today=as_of) for d in data}
    training = sorted(
        (
            row
            for rows in panels.values()
            for row in rows
            if row.in_training_population and row.forward_return is not None
        ),
        key=lambda r: (r.as_of, r.ticker),
    )
    years = sorted({r.as_of.year for r in training})
    if len(training) < _MIN_TRAIN_ROWS or len(years) < _MIN_TRAIN_YEARS + 2:
        return _skipped(
            f"not enough labelled point-in-time history ({len(training)} rows over "
            f"{len(years)} years; need ≥ {_MIN_TRAIN_ROWS} rows over "
            f"≥ {_MIN_TRAIN_YEARS + 2} years)",
            rows_train=len(training),
        )
    x = _to_array(training)
    returns = np.array([r.forward_return for r in training], dtype=np.float64)
    y = is_positive(returns)
    if len(set(y.tolist())) < 2:  # noqa: PLR2004 - two classes
        return _skipped("training labels contain a single class", rows_train=len(training))
    try:
        folds = walk_forward(
            x,
            returns,
            [r.as_of for r in training],
            n_estimators=min(n_estimators, _FOLD_ESTIMATORS),
            min_train_years=_MIN_TRAIN_YEARS,
        )
    except TrainError as exc:
        return _skipped(f"walk-forward validation failed: {exc}", rows_train=len(training))
    metrics = [f.metrics for f in folds]
    summary = gate_summary(metrics)
    passed_gate = should_register(metrics, incumbent_auc=None)

    score_rows = _score_rows(data, panels, as_of)
    if not score_rows:
        return _skipped("no ticker has a recent price to score", rows_train=len(training))

    mean_auc = summary["mean_auc"]
    artifact = ModelArtifact(
        model_name=MODEL_NAME,
        model_version=f"{MODEL_NAME}-{as_of:%Y%m%d}-{uuid.uuid4().hex[:8]}",
        feature_set_version=FEATURE_SET_VERSION,
        mean_auc=float(mean_auc) if mean_auc is not None else 0.0,
        fold_metrics=metrics,
        trained_at=as_of,
    )
    model = make_model(len(training), n_estimators=n_estimators)
    model.fit(x, y)
    try:
        predictions = predict_batch(model, artifact, build_feature_matrix(score_rows))
    except InferenceError as exc:
        return _skipped(f"inference failed: {exc}", rows_train=len(training))
    return _Outcome(
        status="ok" if passed_gate else "below_gate",
        reason=None if passed_gate else _gate_reason(summary),
        rows_train=len(training),
        auc=mean_auc,
        artifact=artifact,
        predictions=predictions,
        as_of_by_ticker={r.ticker: r.as_of for r in score_rows},
        passed_gate=passed_gate,
        report=_report(model, y, folds, summary),
    )


async def _scope_tickers(session: AsyncSession) -> list[str]:
    """Tickers of the user's analysis scope."""
    rows = await session.execute(
        select(Company.ticker).where(scope_filter(await load_scope(session)))
    )
    return sorted(rows.scalars())


async def _replace_outputs(
    session: AsyncSession, outcome: _Outcome, as_of: date, run_at: datetime
) -> None:
    """Replace this day's model outputs (idempotent per ticker/model/day)."""
    assert outcome.artifact is not None  # noqa: S101 - ok outcomes always carry the artifact
    day_start = datetime.combine(as_of, time.min, tzinfo=UTC)
    await session.execute(
        delete(ModelOutput).where(
            ModelOutput.model_name == MODEL_NAME,
            ModelOutput.run_at >= day_start,
            ModelOutput.run_at < day_start + timedelta(days=1),
        )
    )
    for prediction in outcome.predictions:
        session.add(
            ModelOutput(
                ticker=prediction.ticker,
                model_name=prediction.model_name,
                model_version=prediction.model_version,
                run_at=run_at,
                probability=prediction.probability,
                label=prediction.label,
                features_json={
                    "shap_top5": prediction.shap_top5,
                    "feature_set_version": prediction.feature_set_version,
                    "as_of": as_of.isoformat(),
                    "feature_date": outcome.as_of_by_ticker[prediction.ticker].isoformat(),
                    "mean_auc": outcome.artifact.mean_auc,
                    "rows_train": outcome.rows_train,
                },
            )
        )
    await session.commit()


async def _record_run(
    session: AsyncSession, outcome: _Outcome, day: date, now: datetime, scored: int
) -> None:
    """Store the training attempt and its validation report (every status)."""
    session.add(
        MlTrainingRun(
            trained_at=now,
            as_of=day,
            status=outcome.status,
            passed_gate=outcome.passed_gate,
            model_name=MODEL_NAME,
            model_version=outcome.artifact.model_version if outcome.artifact else None,
            mean_auc=outcome.auc,
            rows_train=outcome.rows_train,
            tickers_scored=scored,
            reason=outcome.reason,
            report_json=outcome.report or None,
        )
    )
    await session.commit()


def _result(outcome: _Outcome, scored: int) -> dict[str, Any]:
    return {
        "status": outcome.status,
        "reason": outcome.reason,
        "rows_train": outcome.rows_train,
        "tickers_scored": scored,
        "auc": outcome.auc,
        "model_version": outcome.artifact.model_version if outcome.artifact else None,
    }


async def ml_scoring_job(
    session: AsyncSession,
    *,
    as_of: date | None = None,
    n_estimators: int = 200,
) -> dict[str, Any]:
    """Train the ML model from the clean stored history and write ``model_output`` rows.

    Reads only the database. Training and SHAP inference run in a worker
    thread so the event loop stays responsive. A re-run on the same
    ``as_of`` date replaces that day's Random Forest rows.

    Args:
        session: Async session; committed only when rows are written.
        as_of: Scoring date (default: today, UTC).
        n_estimators: Trees in the final model (validation folds use at most 150).

    Returns:
        JSON-able dict: ``status`` (``ok`` = trained and passed the quality gate,
        ``below_gate`` = trained but under the gate, ``skipped`` = not
        trained), ``reason``, ``rows_train``, ``tickers_scored``, ``auc``
        (mean within-month out-of-sample AUC) and ``model_version``. Every
        attempt stores an :class:`MlTrainingRun` report. A skipped attempt
        (too little history) leaves previous outputs untouched; whether a
        below-gate model is *used* is decided at read time
        (:mod:`app.ml.settings`).
    """
    now = datetime.now(UTC)
    day = as_of or now.date()
    data = await load_ticker_data(session, await _scope_tickers(session))
    if not data:
        outcome = _skipped("no companies in the analysis scope have stored prices")
    else:
        outcome = await asyncio.to_thread(_run_pipeline, data, day, n_estimators)

    scored = len(outcome.predictions)
    if outcome.artifact is not None:
        await _replace_outputs(session, outcome, day, datetime.combine(day, now.timetz()))
    await _record_run(session, outcome, day, now, scored)
    log = logger.info if outcome.status == "ok" else logger.warning
    log(
        "ml_scoring_job_finished",
        status=outcome.status,
        reason=outcome.reason,
        tickers_scored=scored,
        rows_train=outcome.rows_train,
        auc=outcome.auc,
    )
    return _result(outcome, scored)
