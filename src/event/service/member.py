from logging import getLogger
from typing import Any
from uuid import UUID

from sqlalchemy.orm import selectinload

from core.dto.base import dto_dict
from core.dto.pagination import PageDTO, PageParamDTO, PaginationDTO
from core.enum.notify import NotificationCategory
from core.schema.message.notify import NotificationRequest
from core.service.base import BaseService, required_transaction
from core.utils.notify import send_notification
from event.dto.member import (
    MemberCreateDTO,
    MemberDTO,
    MemberFilterDTO,
    MemberPatchDTO,
    MemberPatchRolesDTO,
    MemberPutDTO,
)
from event.dto.role import RolePreviewDTO
from event.dto.scope import CollectiveScopeDTO
from event.exc.event import MemberNotExistsException
from event.filter.member import MemberFilter
from event.models.member import MemberORM
from event.uow.member import MemberUOW

logger = getLogger(__name__)


class MemberService(BaseService[MemberUOW]):
    @staticmethod
    def _to_dto(member: MemberORM) -> MemberDTO:
        return MemberDTO(
            id=member.id,
            collective_id=member.collective_id,
            person_id=member.person_id,
            is_active=member.is_active,
            roles=[
                RolePreviewDTO(id=role.id, name=role.name)
                for role in member.roles
            ],
            created_at=member.created_at,
            edited_at=member.edited_at,
        )

    @required_transaction
    async def _create(self, member_create: MemberCreateDTO) -> MemberORM:
        member_data = dto_dict(member_create, exclude={"roles"})
        return await self.uow.members.create_member_with_roles(
            member_data=member_data, role_ids=member_create.roles
        )

    @required_transaction
    async def _read(self, member_id: UUID) -> MemberORM | None:
        return await self.uow.members.with_roles(member_id)

    @required_transaction
    async def _update(
        self, member_id: UUID, member_data: dict[str, Any], *, flush: bool = False
    ) -> MemberORM:
        await self.uow.members.update_one(member_id, member_data, flush)
        member = await self.uow.members.with_roles(member_id)
        if member is None:
            raise MemberNotExistsException()
        return member

    @required_transaction
    async def _delete(self, member_id: UUID) -> None:
        await self.uow.members.delete_one(member_id)

    @required_transaction
    async def _get_by_person_id(self, person_id: UUID | None) -> list[MemberORM]:
        return await self.uow.members.get_by_person_id(person_id)

    @required_transaction
    async def _was_active(self, member_id: UUID) -> bool:
        member = await self.uow.members.get_by_id(member_id)
        return member is None or member.is_active

    @required_transaction
    async def _collective_name(self, collective_id: UUID) -> str:
        return await self.uow.members.collective_name(collective_id) or ""

    async def _tell_returned(self, member: MemberDTO, collective_name: str) -> None:
        """A member who comes back agrees to the collective's data policy again; the
        list of things to do says what is left."""
        try:
            await send_notification(
                NotificationRequest(
                    person_ids=[member.person_id],
                    category=NotificationCategory.system,
                    title="Вы снова в коллективе",
                    body=f"Вас вернули в коллектив «{collective_name}». Если у "
                    "коллектива есть политика доступа к данным, подтвердите её "
                    "заново в списке «Что сделать».",
                    data={
                        "kind": "member_returned",
                        "collective_id": str(member.collective_id),
                        "member_id": str(member.id),
                    },
                )
            )
        except Exception:
            logger.exception("The return of member %s was not announced", member.id)

    @required_transaction
    async def _patch_roles(
        self, member_id: UUID, member_data: dict[str, Any]
    ) -> MemberORM:
        member = await self.uow.members.get_by_id(member_id)
        if not member:
            raise MemberNotExistsException()

        roles = member_data.pop("roles", None)
        if roles is not None:
            await self.uow.members.replace_roles(
                member_id, member.collective_id, roles
            )

        if member_data:
            await self.uow.members.update_one(
                member_id, member_data, flush=False
            )

        member = await self.uow.members.with_roles(member_id)
        if member is None:
            raise MemberNotExistsException()
        return member

    async def create(self, member_create: MemberCreateDTO) -> MemberDTO:
        async with self.uow as uow:
            member = await self._create(member_create)
            result = self._to_dto(member)
            await uow.commit()
        return result

    async def read(
        self, member_id: UUID, *, scope: CollectiveScopeDTO
    ) -> MemberDTO:
        async with self.uow:
            member = await self._read(member_id)
            if member is None or not scope.allows(member.collective_id):
                raise MemberNotExistsException()
            return self._to_dto(member)

    async def patch(self, member_patch: MemberPatchDTO) -> MemberDTO:
        async with self.uow as uow:
            was_active = await self._was_active(member_patch.id)
            member_data = dto_dict(member_patch, only_set=True, exclude={"id"})
            member = await self._patch_roles(member_patch.id, member_data)
            result = self._to_dto(member)
            name = await self._collective_name(result.collective_id)
            await uow.commit()
        if not was_active and result.is_active:
            await self._tell_returned(result, name)
        return result

    async def patch_roles(
        self, member_id: UUID, patch_data: MemberPatchRolesDTO
    ) -> MemberDTO:
        async with self.uow as uow:
            was_active = await self._was_active(member_id)
            member = await self._patch_roles(
                member_id, dto_dict(patch_data, only_set=True)
            )
            result = self._to_dto(member)
            name = await self._collective_name(result.collective_id)
            await uow.commit()
        if not was_active and result.is_active:
            await self._tell_returned(result, name)
        return result

    async def put(self, member_put: MemberPutDTO) -> MemberDTO:
        async with self.uow as uow:
            was_active = await self._was_active(member_put.id)
            member_data = dto_dict(member_put, exclude={"id"})
            member = await self._patch_roles(member_put.id, member_data)
            result = self._to_dto(member)
            name = await self._collective_name(result.collective_id)
            await uow.commit()
        if not was_active and result.is_active:
            await self._tell_returned(result, name)
        return result

    async def delete(self, member_id: UUID) -> None:
        async with self.uow as uow:
            await self._delete(member_id)
            await uow.commit()

    async def get_my_members(self, person_id: UUID | None) -> list[MemberDTO]:
        if person_id is None:
            return []
        async with self.uow:
            members = await self._get_by_person_id(person_id)
            return [self._to_dto(m) for m in members]

    async def search(
        self,
        filter: MemberFilterDTO,
        page_params: PageParamDTO = PageParamDTO(),
        *,
        scope: CollectiveScopeDTO,
    ) -> PageDTO[MemberDTO]:
        async with self.uow as uow:
            orm_filter = MemberFilter.from_dto(filter)
            items, total = await uow.members.search(
                orm_filter,
                page_params,
                options=[selectinload(MemberORM.roles)],
                scope=None
                if scope.collective_ids is None
                else [uow.members.in_collectives(scope.collective_ids)],
            )
            return PageDTO(
                items=[self._to_dto(item) for item in items],
                pagination=PaginationDTO(
                    page=page_params.page, limit=page_params.limit, total=total
                ),
            )
