from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from core.database.sqlalchemy.core import Base
from core.database.sqlalchemy.mixins.models import TimestampMixin, UUIDMixin

from ._base import ModuleBase


class CollectiveSettingsORM(ModuleBase, Base, TimestampMixin):
    """What a leader set for the collective. `data` keeps only the stored document;
    the defaults fill the rest when it is read."""

    __tablename__ = "collective_settings"

    collective_id: Mapped[UUID] = mapped_column(
        ForeignKey("collective.id", ondelete="CASCADE"), primary_key=True
    )
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    revision: Mapped[int] = mapped_column(default=0)
    edited_by: Mapped[UUID | None] = mapped_column(default=None)
    reminders_due_at: Mapped[datetime | None] = mapped_column(default=None, index=True)
    statuses_due_at: Mapped[datetime | None] = mapped_column(default=None, index=True)


class SettingsPresetORM(ModuleBase, Base, UUIDMixin, TimestampMixin):
    """A part of the settings saved under a name, applied as a patch. Public."""

    __tablename__ = "collective_settings_preset"

    title: Mapped[str] = mapped_column(String(80))
    description: Mapped[str | None] = mapped_column(String(500), default=None)
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    author_user_id: Mapped[UUID] = mapped_column(index=True)
    author_person_id: Mapped[UUID | None] = mapped_column(default=None)
    author_label: Mapped[str | None] = mapped_column(String(80), default=None)
    is_official: Mapped[bool] = mapped_column(default=False)


class ReminderLogORM(ModuleBase, Base):
    """Every reminder sent to a person, by the schedule or by the leader's bell.
    Append-only; the interval of a rule and the bell's cooldown are counted here."""

    __tablename__ = "collective_reminder_log"
    __table_args__ = (
        Index(
            "ix_collective_reminder_log_recent",
            "collective_id",
            "kind",
            "person_id",
            "sent_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    collective_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(16))
    target_id: Mapped[UUID | None]
    person_id: Mapped[UUID]
    manual: Mapped[bool]
    actor_person_id: Mapped[UUID | None]
    sent_at: Mapped[datetime] = mapped_column(server_default=text("clock_timestamp()"))


class StatusTransitionLogORM(ModuleBase, Base):
    """A status an event took by a rule of a collective. Append-only."""

    __tablename__ = "event_status_transition_log"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    event_id: Mapped[UUID] = mapped_column(index=True)
    collective_id: Mapped[UUID]
    from_status: Mapped[str] = mapped_column(String(16))
    to_status: Mapped[str] = mapped_column(String(16))
    rule: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = mapped_column(
        server_default=text("clock_timestamp()")
    )


class SettingsChangeLogORM(ModuleBase, Base):
    """A saved change of a collective's settings: the document before and after.
    Append-only; outlives the collective."""

    __tablename__ = "collective_settings_change_log"
    __table_args__ = (
        Index(
            "ix_collective_settings_change_log_revision",
            "collective_id",
            "revision",
            unique=True,
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    collective_id: Mapped[UUID]
    revision: Mapped[int]
    author_user_id: Mapped[UUID]
    author_person_id: Mapped[UUID | None]
    by_superuser: Mapped[bool]
    preset_id: Mapped[UUID | None]
    preset_title: Mapped[str | None] = mapped_column(String(80))
    before: Mapped[dict[str, Any]]
    after: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = mapped_column(
        server_default=text("clock_timestamp()")
    )
