"""Production wiring of the pipeline: real providers, jobs and sessions."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Company
from app.db.session import get_session_factory
from app.ingestion.edgar import EdgarProvider
from app.ingestion.yahoo_chart import YahooChartProvider
from app.ingestion.yahoo_quote import YahooQuoteProvider
from app.ingestion.yahoo_statements import YahooStatementsProvider
from app.jobs import (
    _analyst_chain,
    _news_chain,
    _price_chain,
    ml_scoring_job,
    scoring_run_job,
    sentiment_scoring_job,
)
from app.pipeline.controller import RunContext
from app.pipeline.runner import PipelineDeps, RunScope, make_runner
from app.seeds.universe import seed_universe


async def build_default_runner(
    scope: RunScope = "full",
) -> Callable[[RunContext], Awaitable[None]]:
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

    # One EDGAR client (one 10 req/s limiter): the statements and history lanes run together.
    edgar = EdgarProvider()
    deps = PipelineDeps(
        seed_universe=seed,
        price_provider=_price_chain(),
        us_statement_provider=edgar,
        eu_statement_provider=YahooStatementsProvider(),
        dividends_provider=YahooChartProvider(),
        news_provider=_news_chain(),
        sentiment_job=sentiment_scoring_job,
        scoring_job=scoring_run_job,
        analyst_provider=_analyst_chain(),
        quotes_provider=YahooQuoteProvider(),
        ml_job=ml_scoring_job,
        history_chart=YahooChartProvider(),
        history_edgar=edgar,
        eu_tickers=eu,
    )
    return make_runner(factory, deps, scope=scope)
