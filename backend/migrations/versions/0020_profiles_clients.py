"""Signature profiles (plain, basic, full, client) and client-specific signatures: clients and assignments.

Revision ID: 0020_profiles_clients
Revises: 0019_automation_v2
Create Date: 2026-12-10
"""
from alembic import op
import sqlalchemy as sa

revision = "0020_profiles_clients"
down_revision = "0019_automation_v2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("templates") as b:
        b.add_column(sa.Column("kind", sa.String(10), nullable=False, server_default="full"))
    op.create_table(
        "clients",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(200), nullable=False, unique=True),
        sa.Column("domains", sa.String(1000), nullable=False),
        sa.Column("logo_url", sa.String(500), nullable=False),
        sa.Column("color", sa.String(9), nullable=False),
        sa.Column("website", sa.String(300), nullable=False),
        sa.Column("active", sa.Boolean, nullable=False),
        sa.Column("created_by", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "client_assignments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("employee_id", sa.Integer, sa.ForeignKey("employees.id"), nullable=False),
        sa.Column("client_id", sa.Integer, sa.ForeignKey("clients.id"), nullable=False),
        sa.Column("template_id", sa.Integer, sa.ForeignKey("templates.id"), nullable=False),
        sa.Column("project", sa.String(200), nullable=False),
        sa.Column("designation", sa.String(200), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("phone", sa.String(50), nullable=False),
        sa.Column("starts_on", sa.Date, nullable=False),
        sa.Column("ends_on", sa.Date, nullable=True),
        sa.Column("auto_use", sa.Boolean, nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("note", sa.String(500), nullable=False),
        sa.Column("decision_note", sa.String(500), nullable=False),
        sa.Column("created_by", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("decided_by", sa.String(320), nullable=False),
        sa.Column("decided_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_client_assignments_employee_id", "client_assignments", ["employee_id"])
    op.create_index("ix_client_assignments_client_id", "client_assignments", ["client_id"])


def downgrade() -> None:
    op.drop_index("ix_client_assignments_client_id", "client_assignments")
    op.drop_index("ix_client_assignments_employee_id", "client_assignments")
    op.drop_table("client_assignments")
    op.drop_table("clients")
    with op.batch_alter_table("templates") as b:
        b.drop_column("kind")
