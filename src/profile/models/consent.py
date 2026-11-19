from datetime import datetime
from profile.enum.consent import ConsentAction
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database.sqlalchemy.core import Base
from core.database.sqlalchemy.mixins.models import UUIDMixin

from ._base import ModuleBase

CONSENT_ACTIONS = tuple(action.value for action in ConsentAction)


class CollectivePolicyORM(ModuleBase, Base, UUIDMixin):
    __tablename__ = "collective_policy"
    __table_args__ = (
        UniqueConstraint(
            "collective_id", "version", name="uq_collective_policy_version"
        ),
    )

    collective_id: Mapped[UUID]
    collective_name: Mapped[str] = mapped_column(String(128))
    version: Mapped[int]
    purpose: Mapped[str] = mapped_column(Text)
    comment: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    text_hash: Mapped[str] = mapped_column(String(64))
    author_person_id: Mapped[UUID]
    author_user_id: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(default=func.now())

    fields: Mapped[list["CollectivePolicyFieldORM"]] = relationship(
        order_by="CollectivePolicyFieldORM.field_key"
    )


class CollectivePolicyFieldORM(ModuleBase, Base):
    __tablename__ = "collective_policy_field"

    policy_id: Mapped[UUID] = mapped_column(
        ForeignKey("collective_policy.id", ondelete="CASCADE"), primary_key=True
    )
    field_key: Mapped[str] = mapped_column(String(64), primary_key=True)


class PolicyConsentORM(ModuleBase, Base, UUIDMixin):
    __tablename__ = "policy_consent"
    __table_args__ = (
        CheckConstraint(
            "action IN (" + ", ".join(f"'{a}'" for a in CONSENT_ACTIONS) + ")",
            name="ck_policy_consent_action",
        ),
        CheckConstraint(
            "action <> 'given' OR (policy_id IS NOT NULL AND text_hash IS NOT NULL "
            "AND user_agent IS NOT NULL)",
            name="ck_policy_consent_evidence",
        ),
        Index(
            "ix_policy_consent_subject",
            "subject_person_id",
            "collective_id",
            "created_at",
        ),
        Index("ix_policy_consent_collective", "collective_id", "created_at"),
    )

    collective_id: Mapped[UUID]
    policy_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("collective_policy.id", ondelete="NO ACTION")
    )
    subject_person_id: Mapped[UUID]
    action: Mapped[str] = mapped_column(String(16))
    text_hash: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(512))
    actor_user_id: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(default=func.clock_timestamp())
