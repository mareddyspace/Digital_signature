"""Reusable blocks for the freeform editor.

Revision ID: 0016_saved_blocks
Revises: 0015_prompt_library
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = "0016_saved_blocks"
down_revision = "0015_prompt_library"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "saved_blocks",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("nodes", sa.Text, nullable=False),
        sa.Column("w", sa.Integer, nullable=False),
        sa.Column("h", sa.Integer, nullable=False),
        sa.Column("created_by", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("saved_blocks")
