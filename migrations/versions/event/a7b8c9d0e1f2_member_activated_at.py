"""when a membership became active last

Revision ID: a7b8c9d0e1f2
Revises: f4a5b6c7d8e9
Create Date: 2026-11-18 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7b8c9d0e1f2"
down_revision: str | None = "f4a5b6c7d8e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "member",
        sa.Column(
            "activated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=True,
        ),
    )
    op.execute("UPDATE member SET activated_at = created_at")
    op.alter_column("member", "activated_at", nullable=False)
    op.execute(
        """
        CREATE FUNCTION member_activation() RETURNS trigger AS $$
        BEGIN
            IF NEW.is_active AND NOT OLD.is_active THEN
                NEW.activated_at := clock_timestamp();
            ELSE
                NEW.activated_at := OLD.activated_at;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER member_activation BEFORE UPDATE ON member "
        "FOR EACH ROW EXECUTE FUNCTION member_activation()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER member_activation ON member")
    op.execute("DROP FUNCTION member_activation()")
    op.drop_column("member", "activated_at")
