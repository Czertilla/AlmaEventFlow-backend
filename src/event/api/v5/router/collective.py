from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from core.dependencies.auth import UserJWTDep
from core.schema.user import UserJWT
from event.api.v2.schema.member_profile import MemberProfileParams
from event.api.v5.docs import MEMBER_PAGE, MEMBER_READ, PRINCIPAL_PAGE
from event.api.v5.schema.matrix import AttendanceMatrixPage, MatrixPageParams
from event.api.v5.schema.profile import (
    CollectiveProfileSummary,
    ProfileMembersPage,
    ProfileMembersParams,
)
from event.api.v5.schema.roster import CollectiveRosterPage, RosterParamsV5
from event.dependency.collective_read import CollectiveReadUOWDep
from event.dto.member_profile import ProfileViewerDTO
from event.service.collective_read import CollectiveReadService

router = APIRouter(prefix="/collectives", tags=["collective"])


def viewer_of(user: UserJWT) -> ProfileViewerDTO:
    return ProfileViewerDTO(person_id=user.person_id, is_superuser=user.is_superuser)


@router.get("/{collective_id:uuid}/roster", responses={**MEMBER_PAGE})
async def get_roster_page(
    collective_id: UUID,
    user: UserJWTDep,
    uow: CollectiveReadUOWDep,
    params: Annotated[RosterParamsV5, Query()],
) -> CollectiveRosterPage:
    """A page of the members with their roles, in the collective's order or the
    reader's own, filtered and keyset-paged on the server. For the leader, the
    active members and superusers."""
    return CollectiveRosterPage.from_dto(
        await CollectiveReadService(uow).roster(
            collective_id, viewer_of(user), params.to_dto()
        )
    )


@router.get("/{collective_id:uuid}/attendance-matrix", responses={**PRINCIPAL_PAGE})
async def get_attendance_matrix_page(
    collective_id: UUID,
    user: UserJWTDep,
    uow: CollectiveReadUOWDep,
    params: Annotated[MatrixPageParams, Query()],
) -> AttendanceMatrixPage:
    """A page of members against a window of the collective's events, with the
    places where they cross. For its leader and superusers."""
    return AttendanceMatrixPage.from_dto(
        await CollectiveReadService(uow).matrix(
            collective_id, viewer_of(user), params.to_dto()
        )
    )


@router.get("/{collective_id:uuid}/profile", responses={**MEMBER_READ})
async def get_collective_profile_summary(
    collective_id: UUID,
    user: UserJWTDep,
    uow: CollectiveReadUOWDep,
    period: Annotated[MemberProfileParams, Query()],
) -> CollectiveProfileSummary:
    """A collective's card with the attendance of its roster, without the member
    list. For the leader, the active members and superusers."""
    return CollectiveProfileSummary.from_dto(
        await CollectiveReadService(uow).profile(
            collective_id, period.to_dto(), viewer_of(user)
        )
    )


@router.get("/{collective_id:uuid}/profile/members", responses={**MEMBER_PAGE})
async def get_collective_profile_members(
    collective_id: UUID,
    user: UserJWTDep,
    uow: CollectiveReadUOWDep,
    params: Annotated[ProfileMembersParams, Query()],
) -> ProfileMembersPage:
    """A page of the profile's members with their counts for the period, sorted
    and keyset-paged on the server."""
    return ProfileMembersPage.from_dto(
        await CollectiveReadService(uow).profile_members(
            collective_id, params.to_dto(), viewer_of(user)
        )
    )
