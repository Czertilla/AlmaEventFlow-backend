from uuid import UUID

from fastapi import APIRouter

from core.dependencies.auth import UserJWTDep
from core.schema.user import UserJWT
from event.api.v4.docs import PRESET_APPLY, SETTINGS_READ, SETTINGS_WRITE
from event.api.v4.schema.settings import (
    CollectiveSettingsPatch,
    CollectiveSettingsRead,
    JoinedRoster,
)
from event.dependency.settings import CollectiveSettingsUOWDep
from event.dto.collective_settings import SettingsViewerDTO
from event.service.collective_settings import CollectiveSettingsService

router = APIRouter(prefix="/collectives", tags=["collective-settings"])

ONE = "/{collective_id:uuid}/settings"


def viewer_of(user: UserJWT) -> SettingsViewerDTO:
    return SettingsViewerDTO(
        user_id=user.id, person_id=user.person_id, is_superuser=user.is_superuser
    )


@router.get(ONE, responses={**SETTINGS_READ})
async def get_collective_settings(
    collective_id: UUID, user: UserJWTDep, uow: CollectiveSettingsUOWDep
) -> CollectiveSettingsRead:
    """The leader, the active members and superusers read them."""
    return CollectiveSettingsRead.from_dto(
        await CollectiveSettingsService(uow).read(collective_id, viewer_of(user))
    )


@router.patch(ONE, responses={**SETTINGS_WRITE})
async def patch_collective_settings(
    collective_id: UUID,
    data: CollectiveSettingsPatch,
    user: UserJWTDep,
    uow: CollectiveSettingsUOWDep,
) -> CollectiveSettingsRead:
    """The leader and superusers change them; what is left out stays."""
    return CollectiveSettingsRead.from_dto(
        await CollectiveSettingsService(uow).patch(
            collective_id, viewer_of(user), data.fragment()
        )
    )


@router.post(f"{ONE}/apply-preset/{{preset_id}}", responses={**PRESET_APPLY})
async def apply_settings_preset(
    collective_id: UUID,
    preset_id: UUID,
    user: UserJWTDep,
    uow: CollectiveSettingsUOWDep,
) -> CollectiveSettingsRead:
    """The preset is applied as a patch: what it leaves out stays."""
    return CollectiveSettingsRead.from_dto(
        await CollectiveSettingsService(uow).apply_preset(
            collective_id, preset_id, viewer_of(user)
        )
    )


@router.get("/{collective_id:uuid}/roster", responses={**SETTINGS_READ})
async def get_joined_roster(
    collective_id: UUID, user: UserJWTDep, uow: CollectiveSettingsUOWDep
) -> JoinedRoster:
    """Every member with when they joined, for the order the settings describe."""
    return JoinedRoster.from_dto(
        await CollectiveSettingsService(uow).roster(collective_id, viewer_of(user))
    )
