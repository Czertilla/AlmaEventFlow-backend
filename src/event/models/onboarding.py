from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import ForeignKey, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from core.database.sqlalchemy.core import Base
from core.database.sqlalchemy.mixins.models import TimestampMixin, UUIDMixin

from ._base import ModuleBase


class OnboardingORM(ModuleBase, Base, UUIDMixin, TimestampMixin):
    """The state of a joining of a person and a collective; how it got there is
    `onboarding_entry`."""

    __tablename__ = "onboarding"

    collective_id: Mapped[UUID] = mapped_column(
        ForeignKey("collective.id", ondelete="CASCADE"), index=True
    )
    person_id: Mapped[UUID] = mapped_column(
        ForeignKey("person.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(16))
    opened_by: Mapped[str] = mapped_column(String(16))
    opened_by_person_id: Mapped[UUID]
    expires_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]
    member_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("member.id", ondelete="SET NULL")
    )


class OnboardingEntryORM(ModuleBase, Base):
    """The feed of an onboarding: messages and decisions, append-only and without
    foreign keys, so it outlives the collective and the person it is about."""

    __tablename__ = "onboarding_entry"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    onboarding_id: Mapped[UUID] = mapped_column(index=True)
    collective_id: Mapped[UUID]
    person_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(16))
    author_side: Mapped[str] = mapped_column(String(16))
    author_person_id: Mapped[UUID | None]
    body: Mapped[str | None] = mapped_column(Text)
    consent: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    """The candidate agreed to the collective's data policy with this decision."""
    user_id: Mapped[UUID | None]
    user_agent: Mapped[str | None] = mapped_column(String(512))
    created_at: Mapped[datetime] = mapped_column(
        server_default=text("clock_timestamp()")
    )


class OnboardingReportORM(ModuleBase, Base):
    """A complaint of one side about the other, read by superusers."""

    __tablename__ = "onboarding_report"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    onboarding_id: Mapped[UUID] = mapped_column(index=True)
    collective_id: Mapped[UUID]
    person_id: Mapped[UUID]
    reporter_person_id: Mapped[UUID]
    reporter_side: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        server_default=text("clock_timestamp()"), index=True
    )


class CollectiveIntakeORM(ModuleBase, Base):
    """A collective that takes no requests now; no row is open."""

    __tablename__ = "collective_intake"

    collective_id: Mapped[UUID] = mapped_column(
        ForeignKey("collective.id", ondelete="CASCADE"), primary_key=True
    )
    is_closed: Mapped[bool] = mapped_column(default=False)
    edited_at: Mapped[datetime] = mapped_column(
        server_default=text("clock_timestamp()")
    )


class PersonIntakeORM(ModuleBase, Base):
    """A person who takes no invitations now; no row takes them."""

    __tablename__ = "person_intake"

    person_id: Mapped[UUID] = mapped_column(
        ForeignKey("person.id", ondelete="CASCADE"), primary_key=True
    )
    blocks_invites: Mapped[bool] = mapped_column(default=False)
    edited_at: Mapped[datetime] = mapped_column(
        server_default=text("clock_timestamp()")
    )

