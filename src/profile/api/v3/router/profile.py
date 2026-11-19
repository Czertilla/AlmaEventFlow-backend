from profile.api.v3.schema.profile import MyProfileReadV3, MyProfileWriteV3
from profile.dependency.account import CallerPersonDep
from profile.dependency.my_profile import MyProfileUOWDep
from profile.dependency.viewer import AccountViewerDep, ViewerDep
from profile.exc.profile import ProfileNotExistsException
from profile.service.my_profile import MyProfileService

from fastapi import APIRouter

from core.dependencies.auth import ActiveUserJWTDep, UserJWTDep
from core.schema.error import (
    ErrorCode,
    auth_responses,
    detail_403,
    entity_not_found_responses,
    error_response,
)

router = APIRouter(prefix="/profiles", tags=["profile"])


@router.get(
    "/my",
    responses={**auth_responses(), **entity_not_found_responses("profile")},
)
async def get_my_profile_v3(
    user: ActiveUserJWTDep,
    person_id: CallerPersonDep,
    viewer: ViewerDep,
    uow: MyProfileUOWDep,
) -> MyProfileReadV3:
    """The whole profile of v2 and the passports, read as the owner (journaled)."""
    if person_id is None:
        raise ProfileNotExistsException()
    return MyProfileReadV3.from_dto(
        await MyProfileService(uow).read(person_id, viewer, with_passports=True)
    )


@router.post(
    "/my",
    responses={
        **auth_responses(),
        **detail_403(ErrorCode.PROFILE_ALREADY_EXISTS),
        **error_response(
            409,
            "The account claims a person that the profile service has no link for",
            {ErrorCode.ACCOUNT_LINK_OUT_OF_SYNC: {}},
        ),
    },
)
async def create_my_profile_v3(
    profile: MyProfileWriteV3,
    user: UserJWTDep,
    viewer: AccountViewerDep,
    uow: MyProfileUOWDep,
) -> MyProfileReadV3:
    """As in v2, with the passports sealed in the same transaction."""
    return MyProfileReadV3.from_dto(
        await MyProfileService(uow).create(
            user.id, profile.to_dto(), viewer, claimed_person_id=user.person_id
        )
    )


@router.put(
    "/my",
    responses={**auth_responses(), **entity_not_found_responses("profile")},
)
async def put_my_profile_v3(
    profile: MyProfileWriteV3,
    user: UserJWTDep,
    person_id: CallerPersonDep,
    viewer: ViewerDep,
    uow: MyProfileUOWDep,
) -> MyProfileReadV3:
    """Replaces the whole profile: a student card, a contact or a passport left out
    is removed; a passport that carries its `id` is kept and changed."""
    if person_id is None:
        raise ProfileNotExistsException()
    return MyProfileReadV3.from_dto(
        await MyProfileService(uow).replace(person_id, profile.to_dto(), viewer)
    )
