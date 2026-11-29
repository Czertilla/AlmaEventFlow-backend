"""notification preferences per type and channel

Revision ID: a4c8e2f6b1d3
Revises: b7f3a9c1d2e4
Create Date: 2026-11-24 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a4c8e2f6b1d3"
down_revision: str | None = "b7f3a9c1d2e4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TYPES = (
    "security.login",
    "account.link",
    "data.changed",
    "data.access",
    "access.request",
    "collective.policy",
    "collective.onboarding",
    "collective.membership",
    "event.attendance",
    "other",
)
SECURITY = ("security.login", "account.link", "data.changed")
CHANNELS = ("webpush", "telegram")


def upgrade() -> None:
    op.create_table(
        "notification_type",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_table(
        "notification_preference",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("type_key", sa.String(length=64), nullable=False),
        sa.Column(
            "transport",
            postgresql.ENUM(name="transport_type", create_type=False),
            nullable=False,
        ),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["type_key"], ["notification_type.key"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "user_id", "type_key", "transport", name="uq_notification_preference_cell"
        ),
    )
    op.create_index(
        op.f("ix_notification_preference_user_id"),
        "notification_preference",
        ["user_id"],
        unique=False,
    )
    op.create_table(
        "notification_settings",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("fallback_email", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.add_column(
        "notification",
        sa.Column("type_key", sa.String(length=64), nullable=True),
    )
    op.add_column("client", sa.Column("failure", sa.String(length=32), nullable=True))
    op.add_column(
        "client",
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=True),
    )

    bind = op.get_bind()
    bind.execute(
        sa.text(
            "INSERT INTO notification_type (key, created_at) "
            "SELECT unnest(CAST(:types AS varchar[])), now()"
        ),
        {"types": list(TYPES)},
    )
    reachable = """
        SELECT DISTINCT p.user_id FROM preference p
        JOIN client c ON c.user_id = p.user_id AND c.transport = p.transport
            AND c.is_active
        WHERE p.is_enabled AND p.transport::text = ANY(CAST(:channels AS text[]))
    """
    bind.execute(
        sa.text(
            f"""
            WITH users AS (SELECT DISTINCT user_id FROM preference),
            reachable AS ({reachable}),
            cells AS (
                SELECT u.user_id, t.key, ch.transport,
                    CASE
                        WHEN ch.transport = 'email' THEN
                            t.key = ANY(CAST(:security AS varchar[]))
                            OR u.user_id NOT IN (SELECT user_id FROM reachable)
                        ELSE coalesce(p.is_enabled, false)
                    END AS is_enabled
                FROM users u
                CROSS JOIN notification_type t
                CROSS JOIN unnest(CAST(:transports AS text[])) AS ch(transport)
                LEFT JOIN preference p ON p.user_id = u.user_id
                    AND p.transport::text = ch.transport
            )
            INSERT INTO notification_preference
                (id, user_id, type_key, transport, is_enabled, created_at)
            SELECT gen_random_uuid(), user_id, key,
                CAST(transport AS transport_type), is_enabled, now()
            FROM cells
            """
        ),
        {
            "channels": list(CHANNELS),
            "security": list(SECURITY),
            "transports": ["email", *CHANNELS],
        },
    )
    bind.execute(
        sa.text(
            f"""
            INSERT INTO notification_settings (user_id, fallback_email, created_at)
            SELECT user_id, true, now() FROM (
                SELECT id AS user_id FROM account
                UNION SELECT user_id FROM preference
            ) AS known
            WHERE user_id NOT IN ({reachable})
            """
        ),
        {"channels": list(CHANNELS)},
    )

    op.drop_index(op.f("ix_preference_user_id"), table_name="preference")
    op.drop_table("preference")


def downgrade() -> None:
    op.create_table(
        "preference",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "transport",
            postgresql.ENUM(name="transport_type", create_type=False),
            nullable=False,
        ),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "transport", name="uq_preference_user_transport"),
    )
    op.create_index(
        op.f("ix_preference_user_id"), "preference", ["user_id"], unique=False
    )
    op.execute(
        """
        INSERT INTO preference (id, user_id, transport, is_enabled, created_at)
        SELECT gen_random_uuid(), user_id, transport, bool_or(is_enabled), now()
        FROM notification_preference GROUP BY user_id, transport
        """
    )
    op.drop_column("client", "failed_at")
    op.drop_column("client", "failure")
    op.drop_column("notification", "type_key")
    op.drop_table("notification_settings")
    op.drop_index(
        op.f("ix_notification_preference_user_id"),
        table_name="notification_preference",
    )
    op.drop_table("notification_preference")
    op.drop_table("notification_type")
