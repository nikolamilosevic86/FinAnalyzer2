"""ML scoring job: stored history → walk-forward model → ``model_output`` rows.

Builds a point-in-time training panel from the database only (no network),
validates a Random Forest with walk-forward CV against the registry's AUC
gate, fits the final model on every labeled row, and writes one
``model_output`` row per scoreable active ticker for the ML pillar
(:func:`app.scoring.job._ml_probabilities` reads them).

Honesty rules (design §4.3, §2.3):

- Historical feature rows use a *synthetic snapshot* derived only from data
  known at the feature date (price on that date + the latest statement
  filed by then). Today's snapshot is used only for today's scoring rows —
  using it for history would leak the future into the training set.
- A model that fails the AUC gate, or a database with too little labeled
  history, yields ``status="skipped"`` with a reason and **writes nothing**
  (the ML pillar then shows an honest N/A); previous outputs are kept.
"""

from __future__ import annotations

import asyncio
import math
import uuid
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import (
    BondYield,
    Company,
    FundamentalsSnapshot,
    MlTrainingRun,
    ModelOutput,
    PriceDaily,
    Statement,
)
from app.ml.features import (
    FEATURE_SET_VERSION,
    FeatureMatrix,
    _statement_known_at,
    build_feature_matrix,
    build_feature_row,
)
from app.ml.infer import InferenceError, PredictionOutput, predict_batch
from app.ml.registry import AUC_GATE, ModelArtifact, should_register
from app.ml.train import FoldMetrics, FoldResult, TrainError, build_labels, walk_forward_train
from app.universe import load_scope, scope_filter

logger = get_logger(__name__)

MODEL_NAME = "random_forest"
# Training history depth: feature years from ``as_of.year - 9`` (≈ 10 years).
_HISTORY_YEARS = 10
# Forward-label horizon (calendar days) — must match ``train.build_labels``.
_LABEL_HORIZON_DAYS = 365
_LABEL_TOLERANCE_DAYS = 14
# First walk-forward fold trains on this many years (adapted down when
# history is shorter; at least one test fold and two train years are kept).
_MIN_TRAIN_YEARS = 3
_MIN_LABELED_YEARS = 3
# Minimum labeled rows to train at all (a handful of rows is noise).
_MIN_TRAIN_ROWS = 50
# A feature date's price must be at most this old (calendar days).
_MAX_PRICE_STALENESS_DAYS = 7
# Price window handed to the feature builder: covers 12m momentum, the
# 52-week range and 1y volatility with slack.
_PRICE_WINDOW_DAYS = 400
_ANNUAL_PERIOD_PREFIX = "FY"
_PREFERRED_STATEMENT_SOURCE = "edgar"
_BOND_SERIES = "AAA"
_REVENUE_CONCEPTS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax")
# Random Forest hyper-parameters mirror ``train.walk_forward_train``.
_RF_MIN_SAMPLES_LEAF = 5
_RF_RANDOM_STATE = 42
# Feature importances kept in the report.
_TOP_FEATURES = 10


@dataclass(frozen=True)
class StatementPeriod:
    """One annual statement period merged across statement types.

    Attributes:
        period_end: Fiscal period end date.
        filed_at: Filing timestamp (EDGAR) or None (Yahoo-sourced); the
            feature builder then assumes ``period_end`` + 90 days.
        values: Concept → finite amount in reporting currency.
    """

    period_end: date
    filed_at: datetime | None
    values: dict[str, float]


@dataclass
class TickerHistory:
    """Stored inputs for one ticker (oldest-first parallel price lists).

    Attributes:
        ticker: The company ticker.
        sector: Sector used to form peer groups for the z-scores.
        dates: Trading dates, ascending.
        adj_close: Adjusted closes (labels, momentum, volatility).
        close: Raw closes (price in the synthetic valuation snapshot).
        statements: Annual statements, any order.
    """

    ticker: str
    sector: str | None
    dates: list[date]
    adj_close: list[float]
    close: list[float]
    statements: list[StatementPeriod] = field(default_factory=list)


@dataclass(frozen=True)
class PanelRow:
    """One point-in-time feature row.

    Attributes:
        ticker: The company ticker.
        as_of: The trading day the features are dated (last bar on/before
            the nominal feature date).
        features: Output of :func:`app.ml.features.build_feature_row`
            (including the ``ticker`` key).
    """

    ticker: str
    as_of: date
    features: dict[str, float | None]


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


def _finite(value: Any) -> float | None:
    """A finite real number as float; bools, strings, NaN and ±inf are not amounts."""
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def synthetic_snapshot(price: float, values: dict[str, float]) -> dict[str, float]:
    """Valuation snapshot derived only from a price and one statement period.

    Args:
        price: Raw close on the feature date (listing currency per share).
        values: Concept → amount of the latest statement known at that date.

    Returns:
        A subset of ``eps_ttm`` (per share), ``pe_ratio``, ``pb_ratio``,
        ``ps_ratio`` (multiples), ``market_cap`` (currency units) and
        ``book_value`` (equity per share). Uncomputable metrics are
        omitted — never fabricated (design §4.3); ``dividend_yield`` is
        always absent historically.
    """
    shares = values.get("CommonStockSharesOutstanding")
    shares = shares if shares is not None and shares > 0 else None
    eps = values.get("EarningsPerShareDiluted")
    if eps is None and shares is not None and (net := values.get("NetIncomeLoss")) is not None:
        eps = net / shares
    equity = values.get("StockholdersEquity")
    revenue = next((values[c] for c in _REVENUE_CONCEPTS if c in values), None)
    snapshot: dict[str, float] = {}
    if eps is not None and price > 0:
        snapshot["eps_ttm"] = eps
        if eps > 0:
            snapshot["pe_ratio"] = price / eps
    if shares is None or price <= 0:
        return snapshot
    market_cap = price * shares
    snapshot["market_cap"] = market_cap
    if revenue is not None and revenue > 0:
        snapshot["ps_ratio"] = market_cap / revenue
    if equity is not None and equity > 0:
        snapshot["pb_ratio"] = market_cap / equity
        snapshot["book_value"] = equity / shares
    return snapshot


def _known_statements(history: TickerHistory, day: date) -> list[StatementPeriod]:
    """Statements public at ``day`` (point-in-time), oldest first."""
    known = [
        s
        for s in history.statements
        if _statement_known_at(filed_at=s.filed_at, period_end=s.period_end, as_of=day)
    ]
    return sorted(known, key=lambda s: s.period_end)


def _statement_payload(known: list[StatementPeriod]) -> dict[str, dict[str, Any]]:
    """Concept → ``{"current", "prior"}`` from the two latest known periods."""
    latest = known[-1].values
    prior = known[-2].values if len(known) > 1 else {}
    return {c: {"current": v, "prior": prior.get(c)} for c, v in latest.items()}


def _bond_yield_at(bond_yields: list[tuple[date, float]], day: date) -> float | None:
    """Latest AAA yield (percent) on/before ``day`` (point-in-time)."""
    index = bisect_right([d for d, _ in bond_yields], day)
    return bond_yields[index - 1][1] if index else None


def _resolve_day(history: TickerHistory, nominal: date) -> int | None:
    """Index of the last bar on/before ``nominal`` if it is fresh enough."""
    index = bisect_right(history.dates, nominal) - 1
    if index < 0:
        return None
    if (nominal - history.dates[index]).days > _MAX_PRICE_STALENESS_DAYS:
        return None
    return index


def _price_window(history: TickerHistory, index: int) -> list[tuple[date, Decimal]]:
    """Adjusted-close bars in the 400 days up to and including ``index``."""
    end = history.dates[index]
    start = bisect_left(history.dates, end - timedelta(days=_PRICE_WINDOW_DAYS))
    return [
        (history.dates[i], Decimal(repr(history.adj_close[i]))) for i in range(start, index + 1)
    ]


def build_panel_rows(
    histories: list[TickerHistory],
    feature_dates: list[date],
    *,
    bond_yields: list[tuple[date, float]] | None = None,
    snapshot_overrides: dict[str, dict[str, Any]] | None = None,
) -> list[PanelRow]:
    """Build point-in-time feature rows for each ticker at each nominal date.

    For every nominal date the ticker's last trading day on/before it is
    used. A row is emitted only when a price is fresh (≤ 7 days old) and
    either a statement was already public at that date or a snapshot
    override exists — a price-only row would be scored on missing data.

    Args:
        histories: Stored inputs per ticker.
        feature_dates: Nominal feature dates (e.g. year-ends).
        bond_yields: AAA yield series ``(date, percent)``, ascending;
            the value known at each date feeds the Graham feature.
        snapshot_overrides: Ticker → real snapshot payload used instead of
            the synthetic one (for today's scoring rows only).

    Returns:
        Rows ordered by nominal date then ticker. Historical rows never
        see data filed after their date: statements are filtered by
        ``filed_at`` (or ``period_end`` + 90 days), prices by date, and
        the snapshot is derived from those alone.
    """
    overrides = snapshot_overrides or {}
    yields = bond_yields or []
    rows: list[PanelRow] = []
    for nominal in sorted(feature_dates):
        prepared: list[tuple[TickerHistory, int, list[StatementPeriod], dict[str, Any]]] = []
        for history in histories:
            index = _resolve_day(history, nominal)
            if index is None:
                continue
            known = _known_statements(history, history.dates[index])
            snapshot = overrides.get(history.ticker)
            if snapshot is None:
                if not known:
                    continue
                snapshot = synthetic_snapshot(history.close[index], known[-1].values)
            prepared.append((history, index, known, snapshot))
        by_sector: dict[str | None, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
        for history, _, _, snapshot in prepared:
            by_sector[history.sector].append((history.ticker, snapshot))
        for history, index, known, snapshot in prepared:
            day = history.dates[index]
            peers = (
                []
                if history.sector is None
                else [s for t, s in by_sector[history.sector] if t != history.ticker]
            )
            latest = known[-1] if known else None
            features = build_feature_row(
                ticker=history.ticker,
                as_of=day,
                price_history=_price_window(history, index),
                statements=_statement_payload(known) if known else None,
                snapshot=snapshot,
                sector_peers=peers,
                statement_filed_at=latest.filed_at if latest else None,
                statement_period_end=latest.period_end if latest else None,
                graham_bond_yield_y=_bond_yield_at(yields, day),
            )
            rows.append(PanelRow(ticker=history.ticker, as_of=day, features=features))
    return rows


def _labels_for_rows(
    histories: dict[str, TickerHistory], rows: list[PanelRow]
) -> dict[tuple[str, date], int | None]:
    """1-year forward labels for panel rows via :func:`build_labels`.

    ``build_labels`` scans the whole series per label, so each ticker gets
    a reduced series holding only its feature dates and the forward windows
    those dates look at (identical labels, far cheaper).
    """
    days_by_ticker: dict[str, list[date]] = defaultdict(list)
    for row in rows:
        days_by_ticker[row.ticker].append(row.as_of)
    labels: dict[tuple[str, date], int | None] = {}
    for ticker, days in days_by_ticker.items():
        history = histories[ticker]
        series: dict[date, Decimal] = {}
        for day in days:
            series[day] = Decimal(repr(history.adj_close[bisect_left(history.dates, day)]))
            forward = day + timedelta(days=_LABEL_HORIZON_DAYS)
            lo = bisect_left(history.dates, forward)
            hi = bisect_right(history.dates, forward + timedelta(days=_LABEL_TOLERANCE_DAYS))
            for i in range(lo, hi):
                series[history.dates[i]] = Decimal(repr(history.adj_close[i]))
        labels.update(build_labels({ticker: series}, feature_dates=days))
    return labels


def _matrix(rows: list[PanelRow]) -> FeatureMatrix:
    """Feature matrix with ``as_of_dates`` filled (the builder leaves it empty)."""
    matrix = build_feature_matrix([row.features for row in rows])
    return replace(matrix, as_of_dates=[row.as_of for row in rows])


def _to_array(values: list[list[float | None]]) -> np.ndarray:
    """Matrix → float array with missing → 0.0 (same convention as train/infer)."""
    raw = np.array([[np.nan if v is None else v for v in row] for row in values], dtype=np.float64)
    return np.nan_to_num(raw, nan=0.0)


def _training_dates(as_of: date) -> list[date]:
    """Year-end nominal dates that can already have a 1-year forward label."""
    horizon = timedelta(days=_LABEL_HORIZON_DAYS + _LABEL_TOLERANCE_DAYS)
    candidates = [date(year, 12, 31) for year in range(as_of.year - _HISTORY_YEARS + 1, as_of.year)]
    return [d for d in candidates if d + horizon <= as_of]


def _skipped(reason: str, rows_train: int = 0, auc: float | None = None) -> _Outcome:
    return _Outcome(status="skipped", reason=reason, rows_train=rows_train, auc=auc)


def _report(
    model: RandomForestClassifier, matrix: FeatureMatrix, y: np.ndarray, folds: list[FoldResult]
) -> dict[str, Any]:
    """JSON validation report: per-year walk-forward metrics and top feature importances."""
    importances = sorted(
        zip(matrix.columns, (float(v) for v in model.feature_importances_), strict=True),
        key=lambda pair: pair[1],
        reverse=True,
    )[:_TOP_FEATURES]
    return {
        "positive_rate": float(np.mean(y)),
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
            }
            for f in folds
        ],
        "feature_importance": [
            {"feature": name, "importance": value} for name, value in importances
        ],
    }


def _run_pipeline(
    histories: list[TickerHistory],
    bond_yields: list[tuple[date, float]],
    snapshots: dict[str, dict[str, Any]],
    as_of: date,
    n_estimators: int,
) -> _Outcome:
    """CPU-bound part: panel → walk-forward CV → gate → final fit → predictions."""
    by_ticker = {h.ticker: h for h in histories}
    panel = build_panel_rows(histories, _training_dates(as_of), bond_yields=bond_yields)
    labels = _labels_for_rows(by_ticker, panel)
    labeled = [r for r in panel if labels.get((r.ticker, r.as_of)) is not None]
    years = sorted({r.as_of.year for r in labeled})
    if len(labeled) < _MIN_TRAIN_ROWS or len(years) < _MIN_LABELED_YEARS:
        return _skipped(
            f"not enough labeled history ({len(labeled)} rows over {len(years)} years; "
            f"need ≥ {_MIN_TRAIN_ROWS} rows over ≥ {_MIN_LABELED_YEARS} years)",
            rows_train=len(labeled),
        )
    train_matrix = _matrix(labeled)
    y = np.array([labels[(r.ticker, r.as_of)] for r in labeled], dtype=np.int64)
    if len(set(y.tolist())) < 2:
        return _skipped("training labels contain a single class", rows_train=len(labeled))

    try:
        folds = walk_forward_train(
            train_matrix, labels, min_train_years=min(_MIN_TRAIN_YEARS, len(years) - 1)
        )
    except TrainError as exc:
        return _skipped(f"walk-forward training failed: {exc}", rows_train=len(labeled))
    # A single-class test year has no AUC; it is dropped rather than failing
    # the gate for a reason that says nothing about model quality.
    evaluable: list[FoldMetrics] = [f.metrics for f in folds if f.metrics.auc is not None]
    if not evaluable:
        return _skipped("no walk-forward fold has a defined AUC", rows_train=len(labeled))
    mean_auc = sum(float(f.auc) for f in evaluable if f.auc is not None) / len(evaluable)
    passed_gate = should_register(evaluable, incumbent_auc=None)

    score_rows = build_panel_rows(
        histories, [as_of], bond_yields=bond_yields, snapshot_overrides=snapshots
    )
    if not score_rows:
        return _skipped("no active ticker has a fresh price and fundamentals to score")

    suffix = uuid.uuid4().hex[:8]
    artifact = ModelArtifact(
        model_name=MODEL_NAME,
        model_version=f"{MODEL_NAME}-{as_of:%Y%m%d}-{suffix}",
        feature_set_version=FEATURE_SET_VERSION,
        mean_auc=mean_auc,
        fold_metrics=list(evaluable),
        trained_at=as_of,
    )

    model = RandomForestClassifier(
        n_estimators=n_estimators,
        min_samples_leaf=_RF_MIN_SAMPLES_LEAF,
        class_weight="balanced",
        random_state=_RF_RANDOM_STATE,
        n_jobs=-1,
    )
    model.fit(_to_array(train_matrix.values), y)
    try:
        predictions = predict_batch(model, artifact, _matrix(score_rows))
    except InferenceError as exc:
        return _skipped(f"inference failed: {exc}", rows_train=len(labeled), auc=mean_auc)
    reason = (
        None
        if passed_gate
        else f"model did not pass the AUC gate (auc={mean_auc:.3f}, gate={AUC_GATE})"
    )
    return _Outcome(
        status="ok" if passed_gate else "below_gate",
        reason=reason,
        rows_train=len(labeled),
        auc=mean_auc,
        artifact=artifact,
        predictions=predictions,
        as_of_by_ticker={r.ticker: r.as_of for r in score_rows},
        passed_gate=passed_gate,
        report=_report(model, train_matrix, y, folds),
    )


async def _load_histories(session: AsyncSession) -> list[TickerHistory]:
    """Companies of the analysis scope with stored prices and annual statements."""
    companies = (
        await session.execute(
            select(Company.ticker, Company.sector).where(scope_filter(await load_scope(session)))
        )
    ).all()
    statements = await _load_statements(session)
    histories: list[TickerHistory] = []
    for ticker, sector in companies:
        rows = (
            await session.execute(
                select(PriceDaily.date, PriceDaily.adj_close, PriceDaily.close)
                .where(PriceDaily.ticker == ticker)
                .order_by(PriceDaily.date)
            )
        ).all()
        dates: list[date] = []
        adj: list[float] = []
        raw: list[float] = []
        for day, adj_close, close in rows:
            adj_value = _finite(adj_close if adj_close is not None else close)
            close_value = _finite(close if close is not None else adj_close)
            if adj_value is None or close_value is None or adj_value <= 0 or close_value <= 0:
                continue
            dates.append(day)
            adj.append(adj_value)
            raw.append(close_value)
        if dates:
            histories.append(
                TickerHistory(
                    ticker=ticker,
                    sector=sector,
                    dates=dates,
                    adj_close=adj,
                    close=raw,
                    statements=statements.get(ticker, []),
                )
            )
    return histories


async def _load_statements(session: AsyncSession) -> dict[str, list[StatementPeriod]]:
    """Annual statements per ticker, merged across statement types.

    EDGAR rows are preferred per ticker (authoritative, carry ``filed_at``);
    other sources are used only when the ticker has none. Payload values are
    untrusted provider data: non-finite numbers are dropped.
    """
    rows = (
        await session.execute(
            select(
                Statement.ticker,
                Statement.period,
                Statement.period_end,
                Statement.source,
                Statement.filed_at,
                Statement.json_payload,
            ).where(Statement.period.like(f"{_ANNUAL_PERIOD_PREFIX}%"))
        )
    ).all()
    sources: dict[str, set[str]] = defaultdict(set)
    for ticker, _, _, source, _, _ in rows:
        sources[ticker].add(source)
    merged: dict[tuple[str, str, str], dict[str, Any]] = {}
    for ticker, period, period_end, source, filed_at, payload in rows:
        if _PREFERRED_STATEMENT_SOURCE in sources[ticker] and source != _PREFERRED_STATEMENT_SOURCE:
            continue
        raw = (payload or {}).get("values")
        values = (
            {str(k): n for k, v in raw.items() if (n := _finite(v)) is not None}
            if isinstance(raw, dict)
            else {}
        )
        entry = merged.setdefault(
            (ticker, period, source), {"period_end": period_end, "filed_at": None, "values": {}}
        )
        entry["values"].update(values)
        if filed_at is not None and (entry["filed_at"] is None or filed_at > entry["filed_at"]):
            entry["filed_at"] = filed_at
    result: dict[str, list[StatementPeriod]] = defaultdict(list)
    for (ticker, _, _), entry in merged.items():
        if entry["values"]:
            result[ticker].append(
                StatementPeriod(entry["period_end"], entry["filed_at"], entry["values"])
            )
    return result


async def _load_snapshots(session: AsyncSession) -> dict[str, dict[str, Any]]:
    """Latest real snapshot payload per ticker (used for today's rows only)."""
    rows = await session.execute(
        select(
            FundamentalsSnapshot.ticker,
            FundamentalsSnapshot.as_of,
            FundamentalsSnapshot.json_payload,
        ).order_by(FundamentalsSnapshot.ticker, FundamentalsSnapshot.as_of)
    )
    return {ticker: dict(payload or {}) for ticker, _, payload in rows}


async def _load_bond_yields(session: AsyncSession) -> list[tuple[date, float]]:
    rows = await session.execute(
        select(BondYield.date, BondYield.value)
        .where(BondYield.series == _BOND_SERIES)
        .order_by(BondYield.date)
    )
    return [(day, float(value)) for day, value in rows if value is not None]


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
    """Train the ML model from stored history and write ``model_output`` rows.

    Reads only the database. Training and SHAP inference run in a worker
    thread so the event loop stays responsive. A re-run on the same
    ``as_of`` date replaces that day's Random Forest rows.

    Args:
        session: Async session; committed only when rows are written.
        as_of: Scoring date (default: today, UTC).
        n_estimators: Trees in the final model (walk-forward CV folds use
            ``train.walk_forward_train``'s fixed 200).

    Returns:
        JSON-able dict: ``status`` (``ok`` = trained and passed the AUC gate,
        ``below_gate`` = trained but under the gate, ``skipped`` = not
        trained), ``reason``, ``rows_train``, ``tickers_scored``, ``auc``
        (mean out-of-sample walk-forward AUC) and ``model_version``. Every
        attempt stores an :class:`MlTrainingRun` report. A skipped attempt
        (too little history) leaves previous outputs untouched; whether a
        below-gate model is *used* is decided at read time
        (:mod:`app.ml.settings`).
    """
    now = datetime.now(UTC)
    day = as_of or now.date()
    histories = await _load_histories(session)
    if not histories:
        outcome = _skipped("no active companies with stored prices")
    else:
        bond_yields = await _load_bond_yields(session)
        snapshots = await _load_snapshots(session)
        outcome = await asyncio.to_thread(
            _run_pipeline, histories, bond_yields, snapshots, day, n_estimators
        )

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
