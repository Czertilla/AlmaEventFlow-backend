from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from profile.enum.consent import ConsentAction
from profile.models.consent import (
    CollectivePolicyFieldORM,
    CollectivePolicyORM,
    PolicyConsentORM,
)
from typing import Any
from uuid import UUID

from sqlalchemy import func, insert, select, text
from sqlalchemy.orm import selectinload

from core.database.sqlalchemy.core import SQLAlchemyRepository


@dataclass(frozen=True, slots=True)
class ConsentRow:
    subject_person_id: UUID
    collective_id: UUID
    policy_id: UUID | None
    action: str
    created_at: datetime


_LOCK = text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))")
_SHARED_LOCK = text("SELECT pg_advisory_xact_lock_shared(hashtextextended(:key, 0))")


def _lock_key(collective_id: UUID) -> str:
    return f"policy_consent:{collective_id}"


class CollectivePolicyRepo(SQLAlchemyRepository[CollectivePolicyORM]):
    model = CollectivePolicyORM

    async def create(
        self, values: dict[str, Any], field_keys: Sequence[str]
    ) -> CollectivePolicyORM:
        policy = await self.add_entity(
            CollectivePolicyORM(
                **values,
                fields=[CollectivePolicyFieldORM(field_key=key) for key in field_keys],
            )
        )
        found = await self.read(policy.id)
        assert found is not None
        return found

    async def read(self, policy_id: UUID) -> CollectivePolicyORM | None:
        stmt = (
            select(CollectivePolicyORM)
            .options(selectinload(CollectivePolicyORM.fields))
            .where(CollectivePolicyORM.id == policy_id)
            .execution_options(populate_existing=True)
        )
        return (await self.execute(stmt)).scalar_one_or_none()

    async def of_collective(self, collective_id: UUID) -> list[CollectivePolicyORM]:
        """Every version of the collective's policy, the latest first."""
        stmt = (
            select(CollectivePolicyORM)
            .options(selectinload(CollectivePolicyORM.fields))
            .where(CollectivePolicyORM.collective_id == collective_id)
            .order_by(CollectivePolicyORM.version.desc())
        )
        return list((await self.execute(stmt)).scalars().all())

    async def of_collectives(
        self, collective_ids: Collection[UUID]
    ) -> list[CollectivePolicyORM]:
        if not collective_ids:
            return []
        stmt = (
            select(CollectivePolicyORM)
            .options(selectinload(CollectivePolicyORM.fields))
            .where(CollectivePolicyORM.collective_id.in_(list(collective_ids)))
            .order_by(
                CollectivePolicyORM.collective_id, CollectivePolicyORM.version.desc()
            )
        )
        return list((await self.execute(stmt)).scalars().all())

    async def latest_version(self, collective_id: UUID) -> int:
        stmt = select(func.max(CollectivePolicyORM.version)).where(
            CollectivePolicyORM.collective_id == collective_id
        )
        return (await self.execute(stmt)).scalar_one_or_none() or 0

    async def by_ids(self, policy_ids: Collection[UUID]) -> list[CollectivePolicyORM]:
        if not policy_ids:
            return []
        stmt = select(CollectivePolicyORM).where(
            CollectivePolicyORM.id.in_(list(policy_ids))
        )
        return list((await self.execute(stmt)).scalars().all())


class PolicyConsentRepo(SQLAlchemyRepository[PolicyConsentORM]):
    model = PolicyConsentORM

    async def lock(self, collective_id: UUID, *, shared: bool = False) -> None:
        """Serialises the consents of a collective against the reads that rely on
        them: a revocation waits for a running read and closes the next one."""
        await self.session.execute(
            _SHARED_LOCK if shared else _LOCK, {"key": _lock_key(collective_id)}
        )

    async def record(self, values: dict[str, Any]) -> None:
        await self.session.execute(insert(PolicyConsentORM), [values])

    async def of_subjects(
        self, collective_ids: Collection[UUID], subjects: Collection[UUID]
    ) -> list[ConsentRow]:
        if not collective_ids or not subjects:
            return []
        stmt = (
            select(
                PolicyConsentORM.subject_person_id,
                PolicyConsentORM.collective_id,
                PolicyConsentORM.policy_id,
                PolicyConsentORM.action,
                PolicyConsentORM.created_at,
            )
            .where(
                PolicyConsentORM.collective_id.in_(list(collective_ids)),
                PolicyConsentORM.subject_person_id.in_(list(subjects)),
            )
            .order_by(PolicyConsentORM.created_at, PolicyConsentORM.id)
        )
        return [ConsentRow(*row) for row in (await self.execute(stmt)).all()]

    async def of_person(self, person_id: UUID) -> list[ConsentRow]:
        stmt = (
            select(
                PolicyConsentORM.subject_person_id,
                PolicyConsentORM.collective_id,
                PolicyConsentORM.policy_id,
                PolicyConsentORM.action,
                PolicyConsentORM.created_at,
            )
            .where(PolicyConsentORM.subject_person_id == person_id)
            .order_by(PolicyConsentORM.created_at, PolicyConsentORM.id)
        )
        return [ConsentRow(*row) for row in (await self.execute(stmt)).all()]

    async def holders(self, collective_id: UUID) -> set[UUID]:
        """The subjects whose last word to the collective is a consent."""
        last = (
            select(
                PolicyConsentORM.subject_person_id,
                PolicyConsentORM.action,
                func.row_number()
                .over(
                    partition_by=PolicyConsentORM.subject_person_id,
                    order_by=(
                        PolicyConsentORM.created_at.desc(),
                        PolicyConsentORM.id.desc(),
                    ),
                )
                .label("n"),
            )
            .where(PolicyConsentORM.collective_id == collective_id)
            .subquery()
        )
        stmt = select(last.c.subject_person_id).where(
            last.c.n == 1, last.c.action == ConsentAction.GIVEN.value
        )
        return set((await self.execute(stmt)).scalars().all())
