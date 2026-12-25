"""Production wiring of the pipeline: real providers, jobs and sessions."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Company
from app.db.session import get_session_factory
from app.ingestion.edgar import EdgarProvider
from app.ingestion.yahoo_chart import YahooChartProvider
from app.ingestion.yfinance import YFinanceProvider
from app.jobs import (
    _news_chain,
    _price_chain,
    _StatementSourceAdapter,
    scoring_run_job,
    sentiment_scoring_job,
)
from app.pipeline.controller import RunContext
from app.pipeline.runner import PipelineDeps, make_runner
from app.seeds.universe import seed_universe


async def build_default_runner() -> Callable[[RunContext], Awaitable[None]]:
    """Build the production runner (provider chains, jobs, EU ticker set)."""
    factory = get_session_factory()
    async with factory() as session:
        eu = set(
            (
                await session.execute(
                    select(Company.ticker).where(
                        Company.is_eurostoxx50.is_(True) | Company.is_dax.is_(True)
                    )
                )
            ).scalars()
        )

    async def seed(session: AsyncSession) -> int:
        return await seed_universe(session)

    deps = PipelineDeps(
        seed_universe=seed,
        price_provider=_price_chain(),
        statement_sources=[
            _StatementSourceAdapter(EdgarProvider()),
            _StatementSourceAdapter(YFinanceProvider()),
        ],
        dividends_provider=YahooChartProvider(),
        news_provider=_news_chain(),
        sentiment_job=sentiment_scoring_job,
        scoring_job=scoring_run_job,
        eu_tickers=eu,
    )
    return make_runner(factory, deps)
