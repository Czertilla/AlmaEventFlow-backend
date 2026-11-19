"""collective access policies, their versions and the consents of members

Revision ID: a6c1e3f5b7d9
Revises: f4a8c2e6b1d9
Create Date: 2026-11-18 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a6c1e3f5b7d9"
down_revision: str | None = "f4a8c2e6b1d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

IMMUTABLE = ("collective_policy", "collective_policy_field", "policy_consent")
VIAS_BEFORE = ("self", "superuser", "grant", "none")
VIAS = ("self", "superuser", "grant", "consent", "none")


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN (" + ", ".join(f"'{value}'" for value in values) + ")"


def upgrade() -> None:
    op.create_table(
        "collective_policy",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("collective_id", sa.Uuid(), nullable=False),
        sa.Column("collective_name", sa.String(length=128), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_hash", sa.String(length=64), nullable=False),
        sa.Column("author_person_id", sa.Uuid(), nullable=False),
        sa.Column("author_user_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "collective_id", "version", name="uq_collective_policy_version"
        ),
    )
    op.create_table(
        "collective_policy_field",
        sa.Column("policy_id", sa.Uuid(), nullable=False),
        sa.Column("field_key", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["policy_id"], ["collective_policy.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("policy_id", "field_key"),
    )
    op.create_table(
        "policy_consent",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("collective_id", sa.Uuid(), nullable=False),
        sa.Column("policy_id", sa.Uuid(), nullable=True),
        sa.Column("subject_person_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("text_hash", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=512), nullable=True),
        sa.Column("actor_user_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            _in("action", ("given", "revoked")), name="ck_policy_consent_action"
        ),
        sa.CheckConstraint(
            "action <> 'given' OR (policy_id IS NOT NULL AND text_hash IS NOT NULL "
            "AND user_agent IS NOT NULL)",
            name="ck_policy_consent_evidence",
        ),
        sa.ForeignKeyConstraint(
            ["policy_id"], ["collective_policy.id"], ondelete="NO ACTION"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_policy_consent_subject",
        "policy_consent",
        ["subject_person_id", "collective_id", "created_at"],
    )
    op.create_index(
        "ix_policy_consent_collective",
        "policy_consent",
        ["collective_id", "created_at"],
    )
    for table in IMMUTABLE:
        op.execute(
            f"CREATE TRIGGER {table}_rows BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION append_only_guard()"
        )
        op.execute(
            f"CREATE TRIGGER {table}_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION append_only_guard()"
        )
    op.add_column(
        "sensitive_access_log", sa.Column("policy_id", sa.Uuid(), nullable=True)
    )
    op.drop_constraint(
        "ck_sensitive_access_log_via", "sensitive_access_log", type_="check"
    )
    op.create_check_constraint(
        "ck_sensitive_access_log_via", "sensitive_access_log", _in("via", VIAS)
    )
    op.drop_constraint(
        "ck_sensitive_access_log_subject", "sensitive_access_log", type_="check"
    )
    op.create_check_constraint(
        "ck_sensitive_access_log_subject",
        "sensitive_access_log",
        "subject_person_id IS NOT NULL OR request_id IS NOT NULL "
        "OR policy_id IS NOT NULL",
    )
    op.create_index(
        "ix_sensitive_access_log_policy", "sensitive_access_log", ["policy_id"]
    )


def downgrade() -> None:
    journal = "ALTER TABLE sensitive_access_log {} TRIGGER sensitive_access_log_rows"
    op.execute(journal.format("DISABLE"))
    op.execute(
        "DELETE FROM sensitive_access_log WHERE via = 'consent' "
        "OR (subject_person_id IS NULL AND request_id IS NULL)"
    )
    op.execute(journal.format("ENABLE"))
    op.drop_index("ix_sensitive_access_log_policy", "sensitive_access_log")
    op.drop_constraint(
        "ck_sensitive_access_log_subject", "sensitive_access_log", type_="check"
    )
    op.create_check_constraint(
        "ck_sensitive_access_log_subject",
        "sensitive_access_log",
        "subject_person_id IS NOT NULL OR request_id IS NOT NULL",
    )
    op.drop_constraint(
        "ck_sensitive_access_log_via", "sensitive_access_log", type_="check"
    )
    op.create_check_constraint(
        "ck_sensitive_access_log_via", "sensitive_access_log", _in("via", VIAS_BEFORE)
    )
    op.drop_column("sensitive_access_log", "policy_id")
    op.drop_table("policy_consent")
    op.drop_table("collective_policy_field")
    op.drop_table("collective_policy")
