"""onboarding: joining a collective by agreement of both sides

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-11-19 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8c9d0e1f2a3"
down_revision: str | None = "a7b8c9d0e1f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = (
    "'requested','invited','accepted','declined','withdrawn','expired','cancelled'"
)
SIDES = "'candidate','leader'"
KINDS = "'message','request','invite','accept','decline','withdraw','expire','cancel'"
APPEND_ONLY = ("onboarding_entry", "onboarding_report")


def _clock() -> sa.TextClause:
    return sa.text("clock_timestamp()")


def upgrade() -> None:
    op.add_column("collective", sa.Column("university_id", sa.Uuid(), nullable=True))
    op.create_index("ix_collective_university_id", "collective", ["university_id"])

    op.create_table(
        "onboarding",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("collective_id", sa.Uuid(), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("opened_by", sa.String(16), nullable=False),
        sa.Column("opened_by_person_id", sa.Uuid(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("member_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["collective_id"], ["collective.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["person_id"], ["person.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["member_id"], ["member.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(f"status IN ({STATUSES})", name="onboarding_status"),
        sa.CheckConstraint(f"opened_by IN ({SIDES})", name="onboarding_opened_by"),
        sa.CheckConstraint(
            "(status IN ('requested','invited')) = (closed_at IS NULL)",
            name="onboarding_closed_at",
        ),
    )
    op.create_index("ix_onboarding_collective_id", "onboarding", ["collective_id"])
    op.create_index("ix_onboarding_person_id", "onboarding", ["person_id"])
    op.create_index(
        "uq_onboarding_open_pair",
        "onboarding",
        ["collective_id", "person_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('requested','invited')"),
    )
    op.create_index(
        "ix_onboarding_open_expires_at",
        "onboarding",
        ["expires_at"],
        postgresql_where=sa.text("status IN ('requested','invited')"),
    )

    op.create_table(
        "onboarding_entry",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("onboarding_id", sa.Uuid(), nullable=False),
        sa.Column("collective_id", sa.Uuid(), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("author_side", sa.String(16), nullable=False),
        sa.Column("author_person_id", sa.Uuid(), nullable=True),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column(
            "consent", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("user_agent", sa.String(length=512), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=_clock(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(f"kind IN ({KINDS})", name="onboarding_entry_kind"),
        sa.CheckConstraint(
            f"author_side IN ({SIDES},'system')", name="onboarding_entry_author_side"
        ),
        sa.CheckConstraint(
            "(author_side = 'system') = (author_person_id IS NULL)",
            name="onboarding_entry_author",
        ),
        sa.CheckConstraint(
            "kind <> 'message' OR length(body) BETWEEN 1 AND 1000",
            name="onboarding_entry_message",
        ),
        sa.CheckConstraint(
            "body IS NULL OR length(body) <= 1000", name="onboarding_entry_body"
        ),
    )
    op.create_index(
        "ix_onboarding_entry_onboarding_id", "onboarding_entry", ["onboarding_id"]
    )
    op.create_index(
        "ix_onboarding_entry_author_created",
        "onboarding_entry",
        ["author_person_id", "created_at"],
    )

    op.create_table(
        "onboarding_report",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("onboarding_id", sa.Uuid(), nullable=False),
        sa.Column("collective_id", sa.Uuid(), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("reporter_person_id", sa.Uuid(), nullable=False),
        sa.Column("reporter_side", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=_clock(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("onboarding_id", "reporter_person_id"),
        sa.CheckConstraint(
            f"reporter_side IN ({SIDES})", name="onboarding_report_side"
        ),
        sa.CheckConstraint(
            "length(reason) BETWEEN 1 AND 1000", name="onboarding_report_reason"
        ),
    )
    op.create_index(
        "ix_onboarding_report_onboarding_id", "onboarding_report", ["onboarding_id"]
    )
    op.create_index(
        "ix_onboarding_report_created_at", "onboarding_report", ["created_at"]
    )

    op.create_table(
        "collective_intake",
        sa.Column("collective_id", sa.Uuid(), nullable=False),
        sa.Column("is_closed", sa.Boolean(), nullable=False),
        sa.Column(
            "edited_at",
            sa.DateTime(timezone=True),
            server_default=_clock(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["collective_id"], ["collective.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("collective_id"),
    )
    op.create_table(
        "person_intake",
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("blocks_invites", sa.Boolean(), nullable=False),
        sa.Column(
            "edited_at",
            sa.DateTime(timezone=True),
            server_default=_clock(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["person_id"], ["person.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("person_id"),
    )

    op.execute(
        """
        CREATE FUNCTION append_only_guard() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME
                USING ERRCODE = 'restrict_violation';
        END;
        $$ LANGUAGE plpgsql
        """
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
    op.drop_table("person_intake")
    op.drop_table("collective_intake")
    op.drop_table("onboarding_report")
    op.drop_table("onboarding_entry")
    op.execute("DROP FUNCTION append_only_guard()")
    op.drop_table("onboarding")
    op.drop_index("ix_collective_university_id", table_name="collective")
    op.drop_column("collective", "university_id")
