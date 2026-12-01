"""A photo uploaded in SignGuard for a person whose directory has none.

Like 0005: used only while the directory has no photo, and directory sync keeps it.

Revision ID: 0008_local_photo
Revises: 0007_assets
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = "0008_local_photo"
down_revision = "0007_assets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("employees") as batch:
        batch.add_column(sa.Column("local_photo_url", sa.String(500), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("employees") as batch:
        batch.drop_column("local_photo_url")
