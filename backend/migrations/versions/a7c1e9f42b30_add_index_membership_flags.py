"""add index membership flags to company

Revision ID: a7c1e9f42b30
Revises: 518f3823386d
Create Date: 2026-12-22

Adds ``is_eurostoxx50`` and ``is_dax`` to ``company`` for the European
universe paths (design §5.1.5): index membership drives the EU provider
routing and the ``index=europe`` universe filter.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c1e9f42b30"
down_revision: str | None = "518f3823386d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the two index-membership boolean columns."""
    op.add_column(
        "company",
        sa.Column("is_eurostoxx50", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "company",
        sa.Column("is_dax", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    """Drop the index-membership columns."""
    op.drop_column("company", "is_dax")
    op.drop_column("company", "is_eurostoxx50")
