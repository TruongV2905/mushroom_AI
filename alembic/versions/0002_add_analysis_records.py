"""Add fruiting_started_at to mushrooms and create analysis_records history table.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "mushrooms",
        sa.Column("fruiting_started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "analysis_records",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column(
            "mushroom_id",
            sa.Integer(),
            sa.ForeignKey("mushrooms.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("analysis_status", sa.String(length=30), nullable=False),
        sa.Column("stage", sa.String(length=30), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("qr_code", sa.String(length=64), nullable=True),
        sa.Column("diameter_cm", sa.Float(), nullable=True),
        sa.Column("white_rim_ratio", sa.Float(), nullable=True),
        sa.Column("growth_rate_cm_per_day", sa.Float(), nullable=True),
        sa.Column("harvest_ready", sa.Boolean(), nullable=True),
        sa.Column("days_until_harvest", sa.Integer(), nullable=True),
        sa.Column("estimation_method", sa.String(length=40), nullable=True),
        sa.Column("detections_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("image_width", sa.Integer(), nullable=False),
        sa.Column("image_height", sa.Integer(), nullable=False),
        sa.Column("image_format", sa.String(length=10), nullable=False),
        sa.Column("model_version", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_analysis_records_mushroom_id", "analysis_records", ["mushroom_id"])


def downgrade() -> None:
    op.drop_index("ix_analysis_records_mushroom_id", table_name="analysis_records")
    op.drop_table("analysis_records")
    op.drop_column("mushrooms", "fruiting_started_at")
