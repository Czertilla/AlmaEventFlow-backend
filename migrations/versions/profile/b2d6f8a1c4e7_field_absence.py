"""optional fields a person has no value for

Revision ID: b2d6f8a1c4e7
Revises: a6c1e3f5b7d9
Create Date: 2026-11-20 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b2d6f8a1c4e7"
down_revision: str | None = "a6c1e3f5b7d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STUDENT_KEYS = ("student.group", "student.student_id", "student.study_terms")


def upgrade() -> None:
    op.create_table(
        "profile_field_absence",
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("field_key", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["person_id"], ["person.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("person_id", "field_key"),
    )
    for key in STUDENT_KEYS:
        op.execute(
            sa.text(
                "INSERT INTO profile_field_absence (person_id, field_key) "
                "SELECT p.id, :key FROM profile p "
                "WHERE NOT EXISTS (SELECT 1 FROM student s WHERE s.id = p.id)"
            ).bindparams(key=key)
        )


def downgrade() -> None:
    op.drop_table("profile_field_absence")
