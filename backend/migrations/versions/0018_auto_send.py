"""Automatic emails: rules (birthdays, work anniversaries, meeting reminders) and the record of each send.

Revision ID: 0018_auto_send
Revises: 0017_sent_emails
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = "0018_auto_send"
down_revision = "0017_sent_emails"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "auto_send_rules",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("template_id", sa.Integer, sa.ForeignKey("occasion_templates.id"), nullable=False),
        sa.Column("sender_email", sa.String(320), nullable=False),
        sa.Column("send_time", sa.String(5), nullable=False),
        sa.Column("utc_offset_minutes", sa.Integer, nullable=False),
        sa.Column("hours_before", sa.Integer, nullable=False),
        sa.Column("external_only", sa.Boolean, nullable=False),
        sa.Column("departments", sa.String(1000), nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("decision_note", sa.String(500), nullable=False),
        sa.Column("created_by", sa.String(320), nullable=False),
        sa.Column("updated_by", sa.String(320), nullable=False),
        sa.Column("decided_by", sa.String(320), nullable=False),
        sa.Column("last_run_at", sa.DateTime, nullable=True),
        sa.Column("last_error", sa.String(1000), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "auto_sends",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("rule_id", sa.Integer, sa.ForeignKey("auto_send_rules.id"), nullable=False),
        sa.Column("key", sa.String(300), nullable=False),
        sa.Column("sent_email_id", sa.Integer, sa.ForeignKey("sent_emails.id"), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("rule_id", "key", name="uq_auto_sends_rule_key"),
    )
    op.create_index("ix_auto_sends_rule_id", "auto_sends", ["rule_id"])


def downgrade() -> None:
    op.drop_index("ix_auto_sends_rule_id", "auto_sends")
    op.drop_table("auto_sends")
    op.drop_table("auto_send_rules")
