"""More person details for signatures: office, city, country (from the directory, with SignGuard
fallbacks) and pronouns, credentials, personal LinkedIn and booking link (SignGuard only).

Revision ID: 0011_person_details
Revises: 0010_aliases
Create Date: 2026-12-02
"""
from alembic import op
import sqlalchemy as sa

revision = "0011_person_details"
down_revision = "0010_aliases"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("employees") as b:
        b.add_column(sa.Column("office_location", sa.String(200), nullable=False, server_default=""))
        b.add_column(sa.Column("city", sa.String(100), nullable=False, server_default=""))
        b.add_column(sa.Column("country", sa.String(100), nullable=False, server_default=""))
        b.add_column(sa.Column("local_office_location", sa.String(200), nullable=False, server_default=""))
        b.add_column(sa.Column("local_city", sa.String(100), nullable=False, server_default=""))
        b.add_column(sa.Column("local_country", sa.String(100), nullable=False, server_default=""))
        b.add_column(sa.Column("pronouns", sa.String(40), nullable=False, server_default=""))
        b.add_column(sa.Column("credentials", sa.String(100), nullable=False, server_default=""))
        b.add_column(sa.Column("personal_linkedin", sa.String(300), nullable=False, server_default=""))
        b.add_column(sa.Column("booking_url", sa.String(300), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("employees") as b:
        b.drop_column("booking_url")
        b.drop_column("personal_linkedin")
        b.drop_column("credentials")
        b.drop_column("pronouns")
        b.drop_column("local_country")
        b.drop_column("local_city")
        b.drop_column("local_office_location")
        b.drop_column("country")
        b.drop_column("city")
        b.drop_column("office_location")
