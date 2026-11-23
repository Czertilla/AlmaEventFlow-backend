from profile.api.v3.schema.profile import (
    AbsentFields,
    MyProfileReadV3,
    MyProfileWriteV3,
)
from profile.dependency.account import CallerPersonDep, RequiredPersonDep
from profile.dependency.my_profile import MyProfileUOWDep
from profile.dependency.viewer import AccountViewerDep, ViewerDep
from profile.exc.profile import ProfileNotExistsException
from profile.service.field_absence import FieldAbsenceService
from profile.service.my_profile import MyProfileService

from fastapi import APIRouter

from core.dependencies.auth import ActiveUserJWTDep, UserJWTDep
from core.schema.error import (
    ErrorCode,
    OpenAPIResponseType,
    auth_responses,
    detail_403,
    detail_404,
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


_ABSENCE_ERRORS: OpenAPIResponseType = {
    **auth_responses(),
    **detail_404(ErrorCode.FIELD_NOT_FOUND),
    **error_response(
        422, "The field is not optional", {ErrorCode.FIELD_NOT_OPTIONAL: {}}
    ),
}


@router.get("/my/absent-fields", responses={**auth_responses()})
async def get_my_absent_fields(
    user: ActiveUserJWTDep, person_id: RequiredPersonDep, uow: MyProfileUOWDep
) -> AbsentFields:
    """The optional fields the caller said they have no value for."""
    return AbsentFields(keys=await FieldAbsenceService(uow).read(person_id))


@router.post("/my/absent-fields", responses={**_ABSENCE_ERRORS})
async def declare_my_absent_fields(
    body: AbsentFields,
    user: ActiveUserJWTDep,
    person_id: RequiredPersonDep,
    uow: MyProfileUOWDep,
) -> AbsentFields:
    """Adds the fields to the declared ones; saving the profile without a student
    card declares the student fields, a value that appears withdraws its field."""
    keys = await FieldAbsenceService(uow).declare(person_id, body.keys)
    return AbsentFields(keys=keys)


@router.delete("/my/absent-fields/{field_key}", responses={**_ABSENCE_ERRORS})
async def withdraw_my_absent_field(
    field_key: str,
    user: ActiveUserJWTDep,
    person_id: RequiredPersonDep,
    uow: MyProfileUOWDep,
) -> AbsentFields:
    keys = await FieldAbsenceService(uow).withdraw(person_id, field_key)
    return AbsentFields(keys=keys)
