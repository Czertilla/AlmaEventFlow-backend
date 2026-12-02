from uuid import UUID

from core.config.settings import settings
from core.dto.pagination import PageDTO, PageParamDTO, PaginationDTO
from core.service.base import BaseService, required_transaction
from event.dto.collective_settings import (
    PresetDTO,
    PresetFilterDTO,
    PresetPatchDTO,
    PresetWriteDTO,
    SettingsInvalidError,
    SettingsViewerDTO,
    check_fragment,
)
from event.exc.settings import (
    CollectiveSettingsInvalidException,
    PresetLeadersOnlyException,
    PresetLimitReachedException,
    PresetNotFoundException,
    PresetNotYoursException,
    PresetOfficialAdminOnlyException,
)
from event.models.settings import SettingsPresetORM
from event.uow.settings import CollectiveSettingsUOW


def _check(data: dict[str, object]) -> None:
    try:
        check_fragment(data)
    except SettingsInvalidError as exc:
        raise CollectiveSettingsInvalidException() from exc


def _text(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


class PresetService(BaseService[CollectiveSettingsUOW]):
    """Public parts of collective settings. A leader keeps up to
    `COLLECTIVE_PRESETS_PER_USER` of them (counted when one is made); a superuser's
    have no limit and are marked official."""

    async def page(
        self, viewer: SettingsViewerDTO, filters: PresetFilterDTO, page: PageParamDTO
    ) -> PageDTO[PresetDTO]:
        async with self.uow:
            rows, total = await self.uow.presets.page(
                viewer.user_id, filters, page.offset, page.limit
            )
            items = [self._dto(row, viewer) for row in rows]
        return PageDTO(
            items=items,
            pagination=PaginationDTO(page=page.page, limit=page.limit, total=total),
        )

    async def read(self, preset_id: UUID, viewer: SettingsViewerDTO) -> PresetDTO:
        async with self.uow:
            return self._dto(await self._get(preset_id), viewer)

    async def create(
        self, viewer: SettingsViewerDTO, data: PresetWriteDTO
    ) -> PresetDTO:
        _check(data.data)
        async with self.uow as uow:
            await self._may_publish(viewer)
            row = SettingsPresetORM(
                title=data.title.strip(),
                description=_text(data.description),
                data=data.data,
                author_user_id=viewer.user_id,
                author_person_id=viewer.person_id,
                author_label=_text(data.author_label),
                is_official=viewer.is_superuser,
            )
            await self.uow.presets.add_entity(row)
            result = self._dto(row, viewer)
            await uow.commit()
        return result

    async def patch(
        self, preset_id: UUID, viewer: SettingsViewerDTO, data: PresetPatchDTO
    ) -> PresetDTO:
        if "data" in data.fields_set:
            _check(data.data or {})
        if "is_official" in data.fields_set and not viewer.is_superuser:
            raise PresetOfficialAdminOnlyException()
        async with self.uow as uow:
            row = await self._own(preset_id, viewer)
            if "title" in data.fields_set and data.title is not None:
                row.title = data.title.strip()
            if "description" in data.fields_set:
                row.description = _text(data.description)
            if "author_label" in data.fields_set:
                row.author_label = _text(data.author_label)
            if "data" in data.fields_set and data.data is not None:
                row.data = data.data
            if "is_official" in data.fields_set and data.is_official is not None:
                row.is_official = data.is_official
            await self.uow.presets.session.flush()
            result = self._dto(row, viewer)
            await uow.commit()
        return result

    async def delete(self, preset_id: UUID, viewer: SettingsViewerDTO) -> None:
        async with self.uow as uow:
            row = await self._own(preset_id, viewer)
            await self.uow.presets.delete_entity(row)
            await uow.commit()

    @required_transaction
    async def _get(self, preset_id: UUID) -> SettingsPresetORM:
        row = await self.uow.presets.get(preset_id)
        if row is None:
            raise PresetNotFoundException()
        return row

    @required_transaction
    async def _own(
        self, preset_id: UUID, viewer: SettingsViewerDTO
    ) -> SettingsPresetORM:
        row = await self._get(preset_id)
        if not viewer.is_superuser and row.author_user_id != viewer.user_id:
            raise PresetNotYoursException()
        return row

    @required_transaction
    async def _may_publish(self, viewer: SettingsViewerDTO) -> None:
        if viewer.is_superuser:
            return
        if (
            viewer.person_id is None
            or not await self.uow.collectives.get_by_principal_id(viewer.person_id)
        ):
            raise PresetLeadersOnlyException()
        if (
            await self.uow.presets.count_of(viewer.user_id)
            >= settings.COLLECTIVE_PRESETS_PER_USER
        ):
            raise PresetLimitReachedException()

    @staticmethod
    def _dto(row: SettingsPresetORM, viewer: SettingsViewerDTO) -> PresetDTO:
        return PresetDTO(
            id=row.id,
            title=row.title,
            description=row.description,
            data=dict(row.data),
            author_label=row.author_label,
            is_official=row.is_official,
            is_mine=row.author_user_id == viewer.user_id,
            author_person_id=row.author_person_id,
            created_at=row.created_at,
            edited_at=row.edited_at,
        )
