"""collective settings, presets, reminders and automatic statuses

Revision ID: c1d2e3f4a5b6
Revises: b8c9d0e1f2a3
Create Date: 2026-11-27 20:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c1d2e3f4a5b6"
down_revision: str | None = "b8c9d0e1f2a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APPEND_ONLY = ("collective_reminder_log", "event_status_transition_log")
NOW = sa.text("clock_timestamp()")


def upgrade() -> None:
    op.create_table(
        "collective_settings",
        sa.Column("collective_id", sa.Uuid(), nullable=False),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("edited_by", sa.Uuid(), nullable=True),
        sa.Column("reminders_due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("statuses_due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["collective_id"], ["collective.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("collective_id"),
    )
    op.create_index(
        "ix_collective_settings_reminders_due_at",
        "collective_settings",
        ["reminders_due_at"],
    )
    op.create_index(
        "ix_collective_settings_statuses_due_at",
        "collective_settings",
        ["statuses_due_at"],
    )
    op.create_table(
        "collective_settings_preset",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=80), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.Column("author_user_id", sa.Uuid(), nullable=False),
        sa.Column("author_person_id", sa.Uuid(), nullable=True),
        sa.Column("author_label", sa.String(length=80), nullable=True),
        sa.Column("is_official", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_collective_settings_preset_author_user_id",
        "collective_settings_preset",
        ["author_user_id"],
    )
    op.create_table(
        "collective_reminder_log",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("collective_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=True),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("manual", sa.Boolean(), nullable=False),
        sa.Column("actor_person_id", sa.Uuid(), nullable=True),
        sa.Column(
            "sent_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_collective_reminder_log_recent",
        "collective_reminder_log",
        ["collective_id", "kind", "person_id", "sent_at"],
    )
    op.create_table(
        "event_status_transition_log",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("collective_id", sa.Uuid(), nullable=False),
        sa.Column("from_status", sa.String(length=16), nullable=False),
        sa.Column("to_status", sa.String(length=16), nullable=False),
        sa.Column("rule", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_event_status_transition_log_event_id",
        "event_status_transition_log",
        ["event_id"],
    )
    for table in APPEND_ONLY:
        op.execute(
            f"CREATE TRIGGER {table}_rows BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION append_only_guard()"
        )
        op.execute(
            f"CREATE TRIGGER {table}_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION append_only_guard()"
        )


def downgrade() -> None:
    op.drop_table("event_status_transition_log")
    op.drop_table("collective_reminder_log")
    op.drop_index(
        "ix_collective_settings_preset_author_user_id",
        table_name="collective_settings_preset",
    )
    op.drop_table("collective_settings_preset")
    op.drop_table("collective_settings")
