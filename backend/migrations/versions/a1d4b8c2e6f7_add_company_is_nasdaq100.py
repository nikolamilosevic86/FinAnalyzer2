"""add company.is_nasdaq100

Revision ID: a1d4b8c2e6f7
Revises: f9c3e1a7b2d5
Create Date: 2026-12-25

Nasdaq-100 membership joins S&P 500, Euro Stoxx 50 and DAX in the common "core"
analysis universe (a few hundred names), so a refresh no longer has to cover every
screened listing. Existing rows default to non-members until the next universe seed.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a1d4b8c2e6f7"
down_revision: str | None = "f9c3e1a7b2d5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the membership flag."""
    op.add_column(
        "company",
        sa.Column("is_nasdaq100", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    """Drop the membership flag."""
    op.drop_column("company", "is_nasdaq100")
