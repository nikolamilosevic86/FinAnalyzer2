"""ML point-in-time history: monthly prices, splits, first-reported facts, S&P entry date

Revision ID: b7e2c9d4a1f3
Revises: a1d4b8c2e6f7
Create Date: 2026-12-25

The ML model (features-v2) trains on monthly snapshots since 2010 built only from data
public at each date: first-reported annual EDGAR facts with their original filing date
(``ml_fundamental``), long monthly price history and split events (to put as-reported
share counts on each date's share basis), and the S&P 500 entry date (point-in-time
index membership, so the training set does not know which companies will join later).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7e2c9d4a1f3"
down_revision: str | None = "a1d4b8c2e6f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the S&P entry date and the three ML history tables."""
    op.add_column("company", sa.Column("sp500_added", sa.Date(), nullable=True))
    op.create_table(
        "ml_price_monthly",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("ticker", sa.String(20), sa.ForeignKey("company.ticker"), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("close", sa.Numeric(18, 6), nullable=False),
        sa.Column("adj_close", sa.Numeric(18, 6), nullable=False),
        sa.Column("high", sa.Numeric(18, 6), nullable=True),
        sa.Column("dividend", sa.Numeric(18, 6), nullable=False),
        sa.UniqueConstraint("ticker", "month", name="uq_ml_price_monthly_ticker_month"),
    )
    op.create_index("ix_ml_price_monthly_ticker", "ml_price_monthly", ["ticker"])
    op.create_table(
        "split_event",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("ticker", sa.String(20), sa.ForeignKey("company.ticker"), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("ratio", sa.Numeric(18, 8), nullable=False),
        sa.UniqueConstraint("ticker", "date", name="uq_split_event_ticker_date"),
    )
    op.create_index("ix_split_event_ticker", "split_event", ["ticker"])
    op.create_table(
        "ml_fundamental",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("ticker", sa.String(20), sa.ForeignKey("company.ticker"), nullable=False),
        sa.Column("concept", sa.String(40), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("value", sa.Numeric(24, 6), nullable=False),
        sa.Column("filed_on", sa.Date(), nullable=False),
        sa.UniqueConstraint("ticker", "concept", "period_end", name="uq_ml_fundamental_fact"),
    )
    op.create_index("ix_ml_fundamental_ticker", "ml_fundamental", ["ticker"])


def downgrade() -> None:
    """Drop the ML history tables and the S&P entry date."""
    op.drop_index("ix_ml_fundamental_ticker", table_name="ml_fundamental")
    op.drop_table("ml_fundamental")
    op.drop_index("ix_split_event_ticker", table_name="split_event")
    op.drop_table("split_event")
    op.drop_index("ix_ml_price_monthly_ticker", table_name="ml_price_monthly")
    op.drop_table("ml_price_monthly")
    op.drop_column("company", "sp500_added")
