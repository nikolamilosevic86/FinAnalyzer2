"""add unique constraint on price_daily (ticker, date)

Revision ID: c5e2a8b94d71
Revises: b3d9f7a81c52
Create Date: 2026-12-22

``price_daily`` had only a non-unique index on (ticker, date), so the
PostgreSQL ``ON CONFLICT DO UPDATE`` upsert in the price sync never
matched and re-runs piled up duplicate bars. The unique constraint makes
the upsert correct and the idempotency guarantee real.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c5e2a8b94d71"
down_revision: str | None = "b3d9f7a81c52"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Dedupe existing rows, then add the unique constraint."""
    # Keep the earliest row per (ticker, date); delete later duplicates.
    op.execute(
        """
        DELETE FROM price_daily a
        USING price_daily b
        WHERE a.id > b.id
          AND a.ticker = b.ticker
          AND a.date = b.date
        """
    )
    op.create_unique_constraint(
        "uq_price_daily_ticker_date", "price_daily", ["ticker", "date"]
    )


def downgrade() -> None:
    """Drop the unique constraint."""
    op.drop_constraint("uq_price_daily_ticker_date", "price_daily", type_="unique")
