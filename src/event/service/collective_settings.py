from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from core.schema.error import ErrorCode
from core.service.base import BaseService, required_transaction
from core.utils.exc.http import VancedHTTPException
from event.dto.collective_settings import (
    CollectiveSettingsDTO,
    CollectiveSettingsReadDTO,
    JoinedRosterDTO,
    RosterQueryDTO,
    SettingsChangeDTO,
    SettingsHistoryDTO,
    SettingsInvalidError,
    SettingsViewerDTO,
    check_fragment,
    dump,
    merge_patch,
    parse,
)
from event.exc.event import CollectiveNotExistsException
from event.exc.settings import (
    CollectiveSettingsInvalidException,
    PresetNotFoundException,
)
from event.models.settings import (
    CollectiveSettingsORM,
    SettingsChangeLogORM,
    SettingsPresetORM,
)
from event.service.roster import collective_spec, read_roster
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
            spec = await collective_spec(self.uow.collective_settings, collective_id)
            page = await read_roster(
                self.uow.roster, self.uow.view, collective_id, spec, query
            )
            return JoinedRosterDTO(
                collective_id=collective_id,
                rows=page.rows,
                next_cursor=page.next_cursor,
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
            result = await self._apply(collective_id, viewer, preset.data, preset)
            await uow.commit()
        return result

    async def history(
        self,
        collective_id: UUID,
        viewer: SettingsViewerDTO,
        before_revision: int | None,
        limit: int,
    ) -> SettingsHistoryDTO:
        """Who saved what, newest first; the leader and superusers read it."""
        async with self.uow:
            await self._manage(collective_id, viewer)
            rows = await self.uow.settings_changes.page(
                collective_id, before_revision, limit
            )
            items = [
                SettingsChangeDTO(
                    revision=row.revision,
                    created_at=row.created_at,
                    author_person_id=row.author_person_id,
                    by_superuser=row.by_superuser,
                    preset_id=row.preset_id,
                    preset_title=row.preset_title,
                    before=parse(row.before),
                    after=parse(row.after),
                )
                for row in rows[:limit]
            ]
        more = len(rows) > limit
        return SettingsHistoryDTO(
            collective_id=collective_id,
            items=items,
            next_cursor=items[-1].revision if more and items else None,
        )

    @required_transaction
    async def _apply(
        self,
        collective_id: UUID,
        viewer: SettingsViewerDTO,
        fragment: Mapping[str, Any],
        preset: SettingsPresetORM | None = None,
    ) -> CollectiveSettingsReadDTO:
        try:
            check_fragment(fragment)
        except SettingsInvalidError as exc:
            raise CollectiveSettingsInvalidException() from exc
        row = await self.uow.collective_settings.lock(collective_id)
        settings = parse(merge_patch(row.data, fragment))
        data = dump(settings)
        if data != row.data:
            await self.uow.settings_changes.add_entity(
                SettingsChangeLogORM(
                    collective_id=collective_id,
                    revision=row.revision + 1,
                    author_user_id=viewer.user_id,
                    author_person_id=viewer.person_id,
                    by_superuser=viewer.is_superuser,
                    preset_id=preset.id if preset is not None else None,
                    preset_title=preset.title if preset is not None else None,
                    before=row.data,
                    after=data,
                )
            )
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


