"""Mark rules created by "Assign" (signature to named people), so assigning someone a new
signature can take them out of their previous assignment. Existing rules are not assignments.

Revision ID: 0006_assignment_rules
Revises: 0005_local_details
Create Date: 2026-11-30
"""
from alembic import op
import sqlalchemy as sa

revision = "0006_assignment_rules"
down_revision = "0005_local_details"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("signature_policies") as batch:
        batch.add_column(sa.Column("assignment", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("signature_policies") as batch:
        batch.drop_column("assignment")
