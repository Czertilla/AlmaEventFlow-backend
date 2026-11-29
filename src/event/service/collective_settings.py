import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from core.schema.error import ErrorCode
from core.service.base import BaseService, required_transaction
from core.utils.exc.http import VancedHTTPException
from event.dto.collective_settings import (
    CollectiveSettingsDTO,
    CollectiveSettingsReadDTO,
    JoinedMemberDTO,
    JoinedRosterDTO,
    MemberSortDTO,
    RosterQueryDTO,
    RosterRowDTO,
    SettingsInvalidError,
    SettingsViewerDTO,
    check_fragment,
    dump,
    merge_patch,
    parse,
)
from event.dto.member_profile import MemberPersonDTO
from event.exc.event import CollectiveNotExistsException
from event.exc.settings import (
    CollectiveSettingsInvalidException,
    PresetNotFoundException,
    RosterCursorInvalidException,
)
from event.models.settings import CollectiveSettingsORM
from event.repository.roster import order_names
from event.uow.settings import CollectiveSettingsUOW


def due_times(
    settings: CollectiveSettingsDTO, now: datetime
) -> tuple[datetime | None, datetime | None]:
    reminders = now if any(r.enabled for _, r in settings.reminders.items()) else None
    statuses = now if settings.status_rules else None
    return reminders, statuses


class CollectiveSettingsService(BaseService[CollectiveSettingsUOW]):
    """What the leader sets for a collective. The leader and superusers change it;
    its active members read it (the order of the member list is theirs too)."""

    async def read(
        self, collective_id: UUID, viewer: SettingsViewerDTO
    ) -> CollectiveSettingsReadDTO:
        async with self.uow:
            can_manage = await self._access(collective_id, viewer)
            row = await self.uow.collective_settings.of(collective_id)
            return self._dto(collective_id, row, can_manage)

    async def roster(
        self, collective_id: UUID, viewer: SettingsViewerDTO, query: RosterQueryDTO
    ) -> JoinedRosterDTO:
        async with self.uow:
            await self._access(collective_id, viewer)
            row = await self.uow.collective_settings.of(collective_id)
            spec = parse(row.data if row is not None else {}).member_sort
            roles = await self.uow.view.roles_of_collective(collective_id)
            ranks = role_ranks(spec, [role.id for role in roles])
            mark = fingerprint(spec)
            names = order_names(spec)
            after = (
                None
                if query.cursor is None
                else _cursor_values(query.cursor, mark, names)
            )
            found = await self.uow.roster.ordered(
                collective_id, spec, ranks, query, after
            )
            page = found[: query.limit]
            held = await self.uow.view.roles_of_members({r.id for r in page})
            rows = [
                RosterRowDTO(
                    member=JoinedMemberDTO(
                        id=r.id,
                        person=MemberPersonDTO(
                            id=r.person_id,
                            surname=r.surname,
                            name=r.name,
                            patronymic=r.patronymic,
                        ),
                        is_active=r.is_active,
                        roles=held.get(r.id, []),
                        joined_at=r.joined_at,
                    ),
                    role_id=r.role_id,
                )
                for r in page
            ]
            next_cursor = (
                [mark, *(_cursor_text(getattr(page[-1], name)) for name in names)]
                if len(found) > query.limit
                else None
            )
            return JoinedRosterDTO(
                collective_id=collective_id, rows=rows, next_cursor=next_cursor
            )

    async def patch(
        self,
        collective_id: UUID,
        viewer: SettingsViewerDTO,
        fragment: Mapping[str, Any],
    ) -> CollectiveSettingsReadDTO:
        async with self.uow as uow:
            await self._manage(collective_id, viewer)
            result = await self._apply(collective_id, viewer, fragment)
            await uow.commit()
        return result

    async def apply_preset(
        self, collective_id: UUID, preset_id: UUID, viewer: SettingsViewerDTO
    ) -> CollectiveSettingsReadDTO:
        async with self.uow as uow:
            await self._manage(collective_id, viewer)
            preset = await self.uow.presets.get(preset_id)
            if preset is None:
                raise PresetNotFoundException()
            result = await self._apply(collective_id, viewer, preset.data)
            await uow.commit()
        return result

    @required_transaction
    async def _apply(
        self,
        collective_id: UUID,
        viewer: SettingsViewerDTO,
        fragment: Mapping[str, Any],
    ) -> CollectiveSettingsReadDTO:
        try:
            check_fragment(fragment)
        except SettingsInvalidError as exc:
            raise CollectiveSettingsInvalidException() from exc
        row = await self.uow.collective_settings.lock(collective_id)
        settings = parse(merge_patch(row.data, fragment))
        data = dump(settings)
        if data != row.data:
            row.data = data
            row.revision += 1
            row.edited_by = viewer.person_id
            row.reminders_due_at, row.statuses_due_at = due_times(
                settings, datetime.now(UTC)
            )
            await self.uow.collective_settings.session.flush()
        return self._dto(collective_id, row, True)

    @staticmethod
    def _dto(
        collective_id: UUID, row: CollectiveSettingsORM | None, can_manage: bool
    ) -> CollectiveSettingsReadDTO:
        return CollectiveSettingsReadDTO(
            collective_id=collective_id,
            settings=parse(row.data if row is not None else {}),
            revision=row.revision if row is not None else 0,
            can_manage=can_manage,
            edited_at=row.edited_at if row is not None else None,
        )

    @required_transaction
    async def _manage(self, collective_id: UUID, viewer: SettingsViewerDTO) -> None:
        if not await self._access(collective_id, viewer):
            raise VancedHTTPException(
                status_code=403, detail=ErrorCode.NOT_COLLECTIVE_PRINCIPAL
            )

    @required_transaction
    async def _access(self, collective_id: UUID, viewer: SettingsViewerDTO) -> bool:
        collective = await self.uow.collectives.get_by_id(collective_id)
        if collective is None:
            raise CollectiveNotExistsException()
        if viewer.is_superuser or (
            viewer.person_id is not None and collective.principal_id == viewer.person_id
        ):
            return True
        if viewer.person_id is not None and viewer.person_id in (
            await self.uow.members.active_person_ids_of(collective_id)
        ):
            return False
        raise VancedHTTPException(
            status_code=403, detail=ErrorCode.NOT_COLLECTIVE_MEMBER
        )


def role_ranks(spec: MemberSortDTO, role_ids: Sequence[UUID]) -> dict[UUID, int]:
    """The place of every counted role: the leader's order first, the rest by name."""
    known = [r for r in spec.role_order if r in role_ids]
    ordered = known + [r for r in role_ids if r not in known]
    counted = [r for r in ordered if r not in spec.exclude_roles]
    return {role_id: index for index, role_id in enumerate(counted)}


def fingerprint(spec: MemberSortDTO) -> str:
    raw = json.dumps(dump_sort(spec), sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()[:16]


def dump_sort(spec: MemberSortDTO) -> dict[str, Any]:
    return {
        "keys": [key.value for key in spec.keys],
        "role_order": [str(r) for r in spec.role_order],
        "exclude_roles": [str(r) for r in spec.exclude_roles],
        "duplicates": spec.duplicates.value,
        "without_role": spec.without_role.value,
        "reset_on_return": spec.reset_on_return,
    }


def _cursor_text(value: Any) -> str:
    return value.isoformat() if isinstance(value, datetime) else str(value)


CURSOR_TYPES: dict[str, Any] = {
    "former": int,
    "rank": int,
    "name_key": str,
    "joined_at": datetime.fromisoformat,
    "id": UUID,
}


def _cursor_values(
    cursor: Sequence[str], mark: str, names: Sequence[str]
) -> list[Any]:
    """The cursor names the order it was made in; a changed order starts over."""
    if len(cursor) != len(names) + 1 or cursor[0] != mark:
        raise RosterCursorInvalidException()
    try:
        return [CURSOR_TYPES[n](v) for n, v in zip(names, cursor[1:], strict=True)]
    except ValueError as exc:
        raise RosterCursorInvalidException() from exc
