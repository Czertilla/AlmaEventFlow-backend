from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from core.dependencies.auth import UserJWTDep
from core.schema.v1.pagination import PageParamV1, PageV1
from event.api.v4.docs import PRESET_CHANGE, PRESET_CREATE, PRESET_READ, responses
from event.api.v4.router.settings import viewer_of
from event.api.v4.schema.preset import (
    PresetCreate,
    PresetPatch,
    PresetRead,
    PresetSection,
)
from event.dependency.settings import CollectiveSettingsUOWDep
from event.dto.collective_settings import PresetFilterDTO
from event.service.preset import PresetService

router = APIRouter(prefix="/presets", tags=["collective-settings"])


@router.get("", responses={**responses()})
async def list_settings_presets(
    user: UserJWTDep,
    uow: CollectiveSettingsUOWDep,
    search: Annotated[str | None, Query(max_length=80)] = None,
    mine: Annotated[
        bool | None, Query(description="Only the caller's own, or only others'.")
    ] = None,
    official: Annotated[bool | None, Query()] = None,
    section: Annotated[
        list[PresetSection] | None,
        Query(description="Only presets that hold every section named."),
    ] = None,
    page_param: PageParamV1 = Depends(PageParamV1),
) -> PageV1[PresetRead]:
    """Every preset, the caller's own first, then the newest."""
    filters = PresetFilterDTO(
        search=search,
        mine=mine,
        official=official,
        sections=[s.value for s in section or []],
    )
    return PageV1[PresetRead].from_dto(
        await PresetService(uow).page(viewer_of(user), filters, page_param.to_dto())
    )


@router.post("", status_code=status.HTTP_201_CREATED, responses={**PRESET_CREATE})
async def create_settings_preset(
    data: PresetCreate, user: UserJWTDep, uow: CollectiveSettingsUOWDep
) -> PresetRead:
    """Leaders publish a limited number of presets; superusers any number."""
    return PresetRead.from_dto(
        await PresetService(uow).create(viewer_of(user), data.to_dto())
    )


@router.get("/{preset_id}", responses={**PRESET_READ})
async def get_settings_preset(
    preset_id: UUID, user: UserJWTDep, uow: CollectiveSettingsUOWDep
) -> PresetRead:
    return PresetRead.from_dto(
        await PresetService(uow).read(preset_id, viewer_of(user))
    )


@router.patch("/{preset_id}", responses={**PRESET_CHANGE})
async def patch_settings_preset(
    preset_id: UUID,
    data: PresetPatch,
    user: UserJWTDep,
    uow: CollectiveSettingsUOWDep,
) -> PresetRead:
    return PresetRead.from_dto(
        await PresetService(uow).patch(preset_id, viewer_of(user), data.to_dto())
    )


@router.delete(
    "/{preset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={**PRESET_CHANGE},
)
async def delete_settings_preset(
    preset_id: UUID, user: UserJWTDep, uow: CollectiveSettingsUOWDep
) -> None:
    await PresetService(uow).delete(preset_id, viewer_of(user))
