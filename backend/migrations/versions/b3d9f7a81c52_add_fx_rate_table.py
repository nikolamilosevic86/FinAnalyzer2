"""add fx_rate table

Revision ID: b3d9f7a81c52
Revises: a7c1e9f42b30
Create Date: 2026-12-22

Adds ``fx_rate`` (pair, date, rate) for daily FX conversion of
portfolio-level aggregates to the base currency (design §5.1.5).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b3d9f7a81c52"
down_revision: str | None = "a7c1e9f42b30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the fx_rate table with its unique (pair, date) constraint."""
    op.create_table(
        "fx_rate",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("pair", sa.String(length=10), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("rate", sa.Numeric(18, 8), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("pair", "date", name="uq_fx_rate_pair_date"),
    )


def downgrade() -> None:
    """Drop the fx_rate table."""
    op.drop_table("fx_rate")
