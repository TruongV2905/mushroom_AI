"""Add original_image_url and annotated_image_url to analysis_records.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "analysis_records",
        sa.Column("original_image_url", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "analysis_records",
        sa.Column("annotated_image_url", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("analysis_records", "annotated_image_url")
    op.drop_column("analysis_records", "original_image_url")
