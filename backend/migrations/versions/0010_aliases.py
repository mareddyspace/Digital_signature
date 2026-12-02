"""People's other email addresses (aliases), so mail to an alias counts as internal.

Revision ID: 0010_aliases
Revises: 0009_feedback
Create Date: 2026-12-02
"""
from alembic import op
import sqlalchemy as sa

revision = "0010_aliases"
down_revision = "0009_feedback"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("employees") as b:
        b.add_column(sa.Column("aliases", sa.Text, nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("employees") as b:
        b.drop_column("aliases")
