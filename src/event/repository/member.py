from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi_filter.contrib.sqlalchemy import Filter
from sqlalchemy import ColumnElement, delete, select
from sqlalchemy.orm import selectinload
from sqlalchemy.sql.base import ExecutableOption

from core.database.sqlalchemy.core import SQLAlchemyRepository
from core.database.sqlalchemy.mixins.repositories import (
    IDRepositoryMixin,
    SearchRepositoryMixin,
    UpsertRepositoryMixin,
)
from core.dto.pagination import PageParams
from event.models.collective import CollectiveORM
from event.models.member import MemberORM as Model
from event.models.member import MemberRoleAssociation
from event.models.role import RoleORM


class MemberRepo(
    SQLAlchemyRepository[Model],
    IDRepositoryMixin[Model, UUID],
    UpsertRepositoryMixin[Model, UUID],
    SearchRepositoryMixin[Model],
):
    model = Model

    async def search(
        self,
        filter: Filter,
        pagination: PageParams,
        *,
        options: Sequence[ExecutableOption] | None = None,
        scope: list[ColumnElement[bool]] | None = None,
    ):
        return await super().search(
            filter, pagination, options=options, scope=scope
        )

    @staticmethod
    def in_collectives(collective_ids: Collection[UUID]) -> ColumnElement[bool]:
        return Model.collective_id.in_(list(collective_ids))

    async def collective_ids_of(self, person_id: UUID) -> set[UUID]:
        """The collectives the person leads or belongs to as an active member."""
        led = select(CollectiveORM.id).where(CollectiveORM.principal_id == person_id)
        joined = select(self.model.collective_id).where(
            self.model.person_id == person_id, self.model.is_active.is_(True)
        )
        return set((await self.execute(led.union(joined))).scalars().all())

    async def active_person_ids_in(
        self, collective_ids: Collection[UUID], candidates: Collection[UUID] | None
    ) -> set[UUID]:
        """Active members of the collectives and their leaders."""
        if not collective_ids:
            return set()
        members = select(self.model.person_id).where(
            self.model.collective_id.in_(list(collective_ids)),
            self.model.is_active.is_(True),
        )
        leaders = select(CollectiveORM.principal_id).where(
            CollectiveORM.id.in_(list(collective_ids)),
            CollectiveORM.principal_id.is_not(None),
        )
        if candidates is not None:
            members = members.where(self.model.person_id.in_(list(candidates)))
            leaders = leaders.where(CollectiveORM.principal_id.in_(list(candidates)))
        return set((await self.execute(members.union(leaders))).scalars().all())

    async def collective_name(self, collective_id: UUID) -> str | None:
        stmt = select(CollectiveORM.name).where(CollectiveORM.id == collective_id)
        return (await self.execute(stmt)).scalar_one_or_none()

    async def active_memberships_of(self, collective_id: UUID) -> dict[UUID, datetime]:
        """The active members and when each membership became active last."""
        stmt = select(self.model.person_id, self.model.activated_at).where(
            self.model.collective_id == collective_id, self.model.is_active.is_(True)
        )
        return {row[0]: row[1] for row in (await self.execute(stmt)).all()}

    async def active_person_ids_of(self, collective_id: UUID) -> set[UUID]:
        stmt = select(self.model.person_id).where(
            self.model.collective_id == collective_id, self.model.is_active.is_(True)
        )
        return set((await self.execute(stmt)).scalars().all())

    async def get_by_person_id(self, person_id: UUID | None) -> list[Model]:
        stmt = (
            select(self.model)
            .options(selectinload(self.model.roles))
            .where(self.model.person_id == person_id)
        )
        return list((await self.execute(stmt)).unique().scalars().all())

    async def get_by_collective_with_person(self, collective_id: UUID) -> list[Model]:
        stmt = (
            select(self.model)
            .options(selectinload(self.model.person))
            .where(self.model.collective_id == collective_id)
        )
        return list((await self.execute(stmt)).unique().scalars().all())

    async def get_with_details(self, member_id: UUID) -> Model | None:
        stmt = (
            select(self.model)
            .options(
                selectinload(self.model.roles), selectinload(self.model.person)
            )
            .where(self.model.id == member_id)
        )
        return (await self.execute(stmt)).unique().scalar_one_or_none()

    async def with_roles(self, member_id: UUID) -> Model | None:
        return await self.get_by_id(
            member_id, options=(selectinload(self.model.roles),)
        )

    async def _assign_roles(
        self, member_id: UUID, collective_id: UUID, role_ids: list[UUID]
    ) -> None:
        stmt = select(RoleORM).where(RoleORM.id.in_(role_ids))
        roles = (await self.execute(stmt)).unique().scalars().all()
        self.session.add_all(
            [
                MemberRoleAssociation(role_id=role.id, member_id=member_id)
                for role in roles
                if role.collective_id == collective_id
            ]
        )
        await self.session.flush()

    async def replace_roles(
        self, member_id: UUID, collective_id: UUID, role_ids: list[UUID]
    ) -> None:
        await self.execute(
            delete(MemberRoleAssociation).where(
                MemberRoleAssociation.member_id == member_id
            )
        )
        if role_ids:
            await self._assign_roles(member_id, collective_id, role_ids)
        else:
            await self.session.flush()

    async def create_member_with_roles(
        self, member_data: dict[str, Any], role_ids: list[UUID]
    ) -> Model:
        member = Model(**member_data)
        self.session.add(member)
        await self.session.flush()

        if role_ids:
            await self._assign_roles(member.id, member.collective_id, role_ids)

        await self.session.refresh(member, ["roles"])
        return member
