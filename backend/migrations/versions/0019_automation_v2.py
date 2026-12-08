"""Automation v2: recurring schedules, prompt-library wording, recipients and senders, approve each email,
holiday rules, retries, people's life events and company holidays.

Revision ID: 0019_automation_v2
Revises: 0018_auto_send
Create Date: 2026-12-08
"""
from alembic import op
import sqlalchemy as sa

revision = "0019_automation_v2"
down_revision = "0018_auto_send"
branch_labels = None
depends_on = None

RULE_COLUMNS = [
    sa.Column("content_mode", sa.String(10), nullable=False, server_default="template"),
    sa.Column("prompt_occasion", sa.String(40), nullable=False, server_default=""),
    sa.Column("prompt_text", sa.Text, nullable=False, server_default=""),
    sa.Column("tone", sa.String(20), nullable=False, server_default="warm"),
    sa.Column("language", sa.String(40), nullable=False, server_default="English"),
    sa.Column("subject_hint", sa.String(300), nullable=False, server_default=""),
    sa.Column("recurrence", sa.String(10), nullable=False, server_default=""),
    sa.Column("cron", sa.String(100), nullable=False, server_default=""),
    sa.Column("start_date", sa.Date, nullable=True),
    sa.Column("end_date", sa.Date, nullable=True),
    sa.Column("recipient_mode", sa.String(20), nullable=False, server_default="person"),
    sa.Column("recipients", sa.Text, nullable=False, server_default=""),
    sa.Column("cc", sa.String(2000), nullable=False, server_default=""),
    sa.Column("sender_mode", sa.String(10), nullable=False, server_default="mailbox"),
    sa.Column("signature_template_id", sa.Integer, sa.ForeignKey("templates.id", name="fk_auto_send_rules_signature"), nullable=True),
    sa.Column("approval", sa.String(10), nullable=False, server_default="once"),
    sa.Column("holiday_rule", sa.String(10), nullable=False, server_default="send"),
    sa.Column("weekend_days", sa.String(20), nullable=False, server_default="5,6"),
    sa.Column("enabled_at", sa.DateTime, nullable=True),
]


def upgrade() -> None:
    with op.batch_alter_table("auto_send_rules") as b:
        for col in RULE_COLUMNS:
            b.add_column(col)
        b.alter_column("template_id", existing_type=sa.Integer, nullable=True)
    with op.batch_alter_table("sent_emails") as b:
        b.add_column(sa.Column("next_attempt_at", sa.DateTime, nullable=True))
        b.add_column(sa.Column("rule_id", sa.Integer, nullable=True))
        b.create_index("ix_sent_emails_rule_id", ["rule_id"])
    with op.batch_alter_table("occasion_days") as b:
        b.add_column(sa.Column("is_holiday", sa.Boolean, nullable=False, server_default=sa.false()))
    op.create_table(
        "person_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("employee_id", sa.Integer, sa.ForeignKey("employees.id"), nullable=False),
        sa.Column("occasion", sa.String(30), nullable=False),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("note", sa.String(300), nullable=False),
        sa.Column("created_by", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_person_events_employee_id", "person_events", ["employee_id"])
    op.create_index("ix_person_events_day", "person_events", ["day"])


def downgrade() -> None:
    op.drop_index("ix_person_events_day", "person_events")
    op.drop_index("ix_person_events_employee_id", "person_events")
    op.drop_table("person_events")
    with op.batch_alter_table("occasion_days") as b:
        b.drop_column("is_holiday")
    with op.batch_alter_table("sent_emails") as b:
        b.drop_index("ix_sent_emails_rule_id")
        b.drop_column("rule_id")
        b.drop_column("next_attempt_at")
    with op.batch_alter_table("auto_send_rules") as b:
        b.alter_column("template_id", existing_type=sa.Integer, nullable=False)
        for col in reversed(RULE_COLUMNS):
            b.drop_column(col.name)
