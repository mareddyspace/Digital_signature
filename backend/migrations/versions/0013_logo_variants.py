"""Other versions of the company logo (stacked, icon only, mono, for light and dark backgrounds).

Revision ID: 0013_logo_variants
Revises: 0012_icon_images
Create Date: 2026-12-02
"""
from alembic import op
import sqlalchemy as sa

revision = "0013_logo_variants"
down_revision = "0012_icon_images"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("brand_kit") as b:
        b.add_column(sa.Column("logo_variants", sa.Text, nullable=False, server_default="{}"))


def downgrade() -> None:
    with op.batch_alter_table("brand_kit") as b:
        b.drop_column("logo_variants")
