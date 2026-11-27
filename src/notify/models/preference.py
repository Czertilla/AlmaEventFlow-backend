from uuid import UUID

from sqlalchemy import Boolean, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.database.sqlalchemy.core import Base
from core.database.sqlalchemy.mixins.models import TimestampMixin, UUIDMixin
from core.enum.notify import TransportTypeEnum

from ._base import ModuleBase, enum_column


class NotificationTypeORM(ModuleBase, Base, TimestampMixin):
    """A notification type this database has seen. A type missing here is new:
    the start of the service copies each user's ``other`` row into it."""

    __tablename__ = "notification_type"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)


class PreferenceORM(ModuleBase, Base, UUIDMixin, TimestampMixin):
    """One cell of a user's matrix: a channel of a notification type. A missing
    cell is the type's default. ``user_id`` has no FK on ``account``."""

    __tablename__ = "notification_preference"

    user_id: Mapped[UUID] = mapped_column(index=True)
    type_key: Mapped[str] = mapped_column(
        String(64), ForeignKey("notification_type.key", ondelete="CASCADE")
    )
    transport: Mapped[TransportTypeEnum] = mapped_column(
        enum_column(TransportTypeEnum, "transport_type")
    )
    is_enabled: Mapped[bool] = mapped_column(Boolean)

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "type_key",
            "transport",
            name="uq_notification_preference_cell",
        ),
    )


class NotificationSettingsORM(ModuleBase, Base, TimestampMixin):
    """Per-user switches outside the matrix. No row means the defaults."""

    __tablename__ = "notification_settings"

    user_id: Mapped[UUID] = mapped_column(primary_key=True)
    fallback_email: Mapped[bool] = mapped_column(Boolean, default=False)
