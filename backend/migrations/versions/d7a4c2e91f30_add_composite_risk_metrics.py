"""add risk metrics to composite_score

Revision ID: d7a4c2e91f30
Revises: c5e2a8b94d71
Create Date: 2026-12-23

Adds ``annualized_vol`` and ``dividend_yield`` (decimal fractions, nullable
= N/A) to ``composite_score`` so the ranking exposes the risk-band and
dividend-yield columns the dashboard requires (design §4.2).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d7a4c2e91f30"
down_revision: str | None = "c5e2a8b94d71"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the nullable risk-metric columns."""
    op.add_column("composite_score", sa.Column("annualized_vol", sa.Numeric(8, 4), nullable=True))
    op.add_column("composite_score", sa.Column("dividend_yield", sa.Numeric(8, 6), nullable=True))


def downgrade() -> None:
    """Drop the risk-metric columns."""
    op.drop_column("composite_score", "dividend_yield")
    op.drop_column("composite_score", "annualized_vol")
