"""Images uploaded in SignGuard (logos, banner images), served at a public address email apps can load.

Revision ID: 0007_assets
Revises: 0006_assignment_rules
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = "0007_assets"
down_revision = "0006_assignment_rules"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assets",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("filename", sa.String(200), nullable=False),
        sa.Column("content_type", sa.String(50), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("created_by", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("assets")
