"""Details an admin fills in when the directory has none (phone, mobile, job title).

The directory stays the source of truth: these values are used only while the directory field
is empty, and directory sync keeps them.

Revision ID: 0005_local_details
Revises: 0004_signature_event_source
Create Date: 2026-11-29
"""
from alembic import op
import sqlalchemy as sa

revision = "0005_local_details"
down_revision = "0004_signature_event_source"
branch_labels = None
depends_on = None

COLUMNS = (("local_job_title", 200), ("local_phone", 50), ("local_mobile", 50))


def upgrade() -> None:
    with op.batch_alter_table("employees") as batch:
        for name, length in COLUMNS:
            batch.add_column(sa.Column(name, sa.String(length), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("employees") as batch:
        for name, _ in reversed(COLUMNS):
            batch.drop_column(name)
