"""Occasions: people's dates, the occasion template library, festival/company days, scheduled messages.

Revision ID: 0014_occasions
Revises: 0013_logo_variants
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = "0014_occasions"
down_revision = "0013_logo_variants"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("employees") as b:
        b.add_column(sa.Column("birthday", sa.String(5), nullable=False, server_default=""))
        b.add_column(sa.Column("joined_on", sa.Date, nullable=True))
        b.add_column(sa.Column("wedding_anniversary", sa.String(5), nullable=False, server_default=""))
        b.add_column(sa.Column("wedding_shared", sa.Boolean, nullable=False, server_default=sa.false()))
        b.add_column(sa.Column("celebrate", sa.Boolean, nullable=False, server_default=sa.true()))

    op.create_table(
        "occasion_templates",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("occasion", sa.String(40), nullable=False),
        sa.Column("tone", sa.String(20), nullable=False),
        sa.Column("language", sa.String(40), nullable=False),
        sa.Column("subject", sa.String(300), nullable=False),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("variants", sa.Text, nullable=False, server_default="[]"),
        sa.Column("signature_template_id", sa.Integer, sa.ForeignKey("templates.id"), nullable=True),
        sa.Column("image_url", sa.String(500), nullable=False),
        sa.Column("image_alt", sa.String(200), nullable=False),
        sa.Column("cta_text", sa.String(60), nullable=False),
        sa.Column("cta_url", sa.String(500), nullable=False),
        sa.Column("departments", sa.String(1000), nullable=False),
        sa.Column("people", sa.Text, nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("decision_note", sa.String(500), nullable=False),
        sa.Column("created_by", sa.String(320), nullable=False),
        sa.Column("updated_by", sa.String(320), nullable=False),
        sa.Column("submitted_by", sa.String(320), nullable=False),
        sa.Column("decided_by", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.Column("decided_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_occasion_templates_occasion", "occasion_templates", ["occasion"])

    op.create_table(
        "occasion_days",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("occasion", sa.String(40), nullable=False),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("yearly", sa.Boolean, nullable=False),
        sa.Column("countries", sa.String(500), nullable=False),
        sa.Column("template_id", sa.Integer, sa.ForeignKey("occasion_templates.id"), nullable=True),
        sa.Column("created_by", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_occasion_days_day", "occasion_days", ["day"])

    op.create_table(
        "occasion_schedules",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("template_id", sa.Integer, sa.ForeignKey("occasion_templates.id"), nullable=False),
        sa.Column("sender_email", sa.String(320), nullable=False),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("honoree_id", sa.Integer, sa.ForeignKey("employees.id"), nullable=True),
        sa.Column("honoree_name", sa.String(200), nullable=False),
        sa.Column("recipients", sa.String(2000), nullable=False),
        sa.Column("note", sa.String(500), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("created_by", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("done_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_occasion_schedules_sender_email", "occasion_schedules", ["sender_email"])
    op.create_index("ix_occasion_schedules_day", "occasion_schedules", ["day"])


def downgrade() -> None:
    op.drop_index("ix_occasion_schedules_day", "occasion_schedules")
    op.drop_index("ix_occasion_schedules_sender_email", "occasion_schedules")
    op.drop_table("occasion_schedules")
    op.drop_index("ix_occasion_days_day", "occasion_days")
    op.drop_table("occasion_days")
    op.drop_index("ix_occasion_templates_occasion", "occasion_templates")
    op.drop_table("occasion_templates")
    with op.batch_alter_table("employees") as b:
        for col in ("celebrate", "wedding_shared", "wedding_anniversary", "joined_on", "birthday"):
            b.drop_column(col)
