"""Prompt library: prompt history (with favourites) and favourite occasion templates.

Revision ID: 0015_prompt_library
Revises: 0014_occasions
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = "0015_prompt_library"
down_revision = "0014_occasions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "prompt_runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("employee_email", sa.String(320), nullable=False),
        sa.Column("occasion", sa.String(40), nullable=False),
        sa.Column("tone", sa.String(20), nullable=False),
        sa.Column("language", sa.String(40), nullable=False),
        sa.Column("prompt", sa.Text, nullable=False),
        sa.Column("notes", sa.String(500), nullable=False),
        sa.Column("engine", sa.String(20), nullable=False),
        sa.Column("variants", sa.Text, nullable=False),
        sa.Column("favourite", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_prompt_runs_employee_email", "prompt_runs", ["employee_email"])
    op.create_table(
        "occasion_favourites",
        sa.Column("employee_email", sa.String(320), primary_key=True),
        sa.Column("template_id", sa.Integer, sa.ForeignKey("occasion_templates.id"), primary_key=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("occasion_favourites")
    op.drop_index("ix_prompt_runs_employee_email", "prompt_runs")
    op.drop_table("prompt_runs")
