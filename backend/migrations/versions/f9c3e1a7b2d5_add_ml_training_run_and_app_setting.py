"""add ml_training_run and app_setting

Revision ID: f9c3e1a7b2d5
Revises: e8b5d3a97c14
Create Date: 2026-12-25

``ml_training_run`` stores every ML training attempt with its walk-forward
validation report (per-year AUC, feature importance) so the dashboard can show
how well the model performed and whether it passed the quality gate.
``app_setting`` holds the user's choice to use or skip the ML model.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f9c3e1a7b2d5"
down_revision: str | None = "e8b5d3a97c14"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the two tables."""
    op.create_table(
        "ml_training_run",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("trained_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("passed_gate", sa.Boolean(), nullable=False),
        sa.Column("model_name", sa.String(100), nullable=False),
        sa.Column("model_version", sa.String(100)),
        sa.Column("mean_auc", sa.Numeric(8, 6)),
        sa.Column("rows_train", sa.Integer(), nullable=False),
        sa.Column("tickers_scored", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("report_json", sa.JSON()),
    )
    op.create_index("ix_ml_training_run_trained_at", "ml_training_run", ["trained_at"])
    op.create_table(
        "app_setting",
        sa.Column("key", sa.String(100), primary_key=True),
        sa.Column("value", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    """Drop the two tables."""
    op.drop_table("app_setting")
    op.drop_index("ix_ml_training_run_trained_at", table_name="ml_training_run")
    op.drop_table("ml_training_run")
