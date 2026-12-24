"""widen price_daily.volume to bigint

Revision ID: e8b5d3a97c14
Revises: d7a4c2e91f30
Create Date: 2026-12-24

``volume`` was ``integer`` (int32, max 2,147,483,647) but share counts are
unbounded: the RWAX ETF traded 2,307,462,300 shares in one session, so the
full-universe price backfill aborted with asyncpg ``value out of int32
range``. Widen to ``bigint`` (int64). No data change — existing values all
fit in int32 and are preserved as-is.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e8b5d3a97c14"
down_revision: str | None = "d7a4c2e91f30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Widen price_daily.volume from integer to bigint."""
    op.alter_column(
        "price_daily",
        "volume",
        existing_type=sa.Integer(),
        type_=sa.BigInteger(),
        existing_nullable=False,
        comment=None,
        postgresql_using="volume::bigint",
    )


def downgrade() -> None:
    """Shrink back to integer (fails if any row exceeds the int32 max)."""
    op.alter_column(
        "price_daily",
        "volume",
        existing_type=sa.BigInteger(),
        type_=sa.Integer(),
        existing_nullable=False,
        postgresql_using="volume::integer",
    )
