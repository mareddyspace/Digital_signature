"""Emails SignGuard sends itself through Microsoft Graph, with their delivery status.

Revision ID: 0017_sent_emails
Revises: 0016_saved_blocks
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = "0017_sent_emails"
down_revision = "0016_saved_blocks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sent_emails",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("sender_email", sa.String(320), nullable=False),
        sa.Column("recipients", sa.String(4000), nullable=False),
        sa.Column("cc", sa.String(4000), nullable=False),
        sa.Column("subject", sa.String(300), nullable=False),
        sa.Column("body_html", sa.Text, nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("template_id", sa.Integer, nullable=True),
        sa.Column("run_id", sa.Integer, nullable=True),
        sa.Column("signature_name", sa.String(200), nullable=False),
        sa.Column("verification_code", sa.String(20), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("error", sa.String(1000), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("request_id", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("sent_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_sent_emails_sender_email", "sent_emails", ["sender_email"])
    op.create_index("ix_sent_emails_status", "sent_emails", ["status"])


def downgrade() -> None:
    op.drop_index("ix_sent_emails_status", "sent_emails")
    op.drop_index("ix_sent_emails_sender_email", "sent_emails")
    op.drop_table("sent_emails")
