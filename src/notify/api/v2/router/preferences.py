from fastapi import APIRouter

from core.dependencies.auth import ActiveUserJWTDep
from core.schema.error import ErrorCode, auth_responses, detail_400, error_response
from notify.api.v2.schema.preference import (
    PreferenceMatrixPatch,
    PreferenceMatrixRead,
)
from notify.dependency.preference import PreferenceUOWDep
from notify.service.preference import PreferenceService

router = APIRouter(prefix="/preferences", tags=["notify"])


@router.get("/my", responses={**auth_responses()})
async def get_my_preference_matrix(
    user: ActiveUserJWTDep,
    uow: PreferenceUOWDep,
) -> PreferenceMatrixRead:
    return PreferenceMatrixRead.from_dto(
        await PreferenceService(uow).get_matrix(user.id)
    )


@router.patch(
    "/my",
    responses={
        **auth_responses(),
        **detail_400(ErrorCode.NOTIFY_TRANSPORT_NOT_SUPPORTED),
        **error_response(
            422,
            "Unknown type, a type left without a channel, or a security type left "
            "without a connected one",
            {
                code: {"summary": code.value}
                for code in (
                    ErrorCode.NOTIFY_TYPE_UNKNOWN,
                    ErrorCode.NOTIFY_TYPE_WITHOUT_CHANNEL,
                    ErrorCode.NOTIFY_TYPE_WITHOUT_CONNECTED_CHANNEL,
                )
            },
        ),
    },
)
async def patch_my_preference_matrix(
    data: PreferenceMatrixPatch,
    user: ActiveUserJWTDep,
    uow: PreferenceUOWDep,
) -> PreferenceMatrixRead:
    """Changes the given cells; the others stay. Every type keeps a channel on."""
    return PreferenceMatrixRead.from_dto(
        await PreferenceService(uow).patch_matrix(user.id, data.to_dto())
    )
