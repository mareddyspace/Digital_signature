"""Answers to the feedback question in signatures.

Revision ID: 0009_feedback
Revises: 0008_local_photo
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = "0009_feedback"
down_revision = "0008_local_photo"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "feedback_responses",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("sender_email", sa.String(320), nullable=False),
        sa.Column("department", sa.String(200), nullable=False, server_default=""),
        sa.Column("rating", sa.String(10), nullable=False),
        sa.Column("comment", sa.String(500), nullable=False, server_default=""),
        sa.Column("source_hash", sa.String(64), nullable=False, server_default=""),
    )
    op.create_index("ix_feedback_responses_created_at", "feedback_responses", ["created_at"])
    op.create_index("ix_feedback_responses_sender_email", "feedback_responses", ["sender_email"])


def downgrade() -> None:
    op.drop_index("ix_feedback_responses_sender_email", "feedback_responses")
    op.drop_index("ix_feedback_responses_created_at", "feedback_responses")
    op.drop_table("feedback_responses")
