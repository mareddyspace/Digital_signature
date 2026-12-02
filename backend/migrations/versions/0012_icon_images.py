"""Icon images uploaded per social network in the Brand kit.

Revision ID: 0012_icon_images
Revises: 0011_person_details
Create Date: 2026-12-02
"""
from alembic import op
import sqlalchemy as sa

revision = "0012_icon_images"
down_revision = "0011_person_details"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("brand_kit") as b:
        b.add_column(sa.Column("icon_images", sa.Text, nullable=False, server_default="{}"))


def downgrade() -> None:
    with op.batch_alter_table("brand_kit") as b:
        b.drop_column("icon_images")
