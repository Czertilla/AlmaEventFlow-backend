from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from core.dependencies.auth import UserJWTDep
from core.schema.user import UserJWT
from core.schema.v1.pagination import PageParamV1, PageV1
from event.api.v3.docs import (
    CARD_ERRORS,
    DIRECTORY_ERRORS,
    INTAKE_ERRORS,
    INVITE_ERRORS,
    REQUEST_ERRORS,
)
from event.api.v3.schema.collective import CollectiveCard, CollectiveDirectoryFilter
from event.api.v3.schema.onboarding import (
    CollectiveIntake,
    CollectiveIntakeWrite,
    OnboardingDetail,
    OnboardingInviteCreate,
    OnboardingRequestCreate,
)
from event.dependency.onboarding import OnboardingUOWDep
from event.dto.member_profile import ProfileViewerDTO
from event.service.onboarding import OnboardingService

router = APIRouter(prefix="/collectives", tags=["onboarding"])

ONE = "/{collective_id:uuid}"


def _viewer(user: UserJWT) -> ProfileViewerDTO:
    return ProfileViewerDTO(person_id=user.person_id, is_superuser=user.is_superuser)


@router.get("", responses={**DIRECTORY_ERRORS})
async def get_collective_directory(
    user: UserJWTDep,
    uow: OnboardingUOWDep,
    search: Annotated[str | None, Query(max_length=128)] = None,
    university_id: UUID | None = None,
    is_verified: bool | None = None,
    page_param: PageParamV1 = Depends(PageParamV1),
) -> PageV1[CollectiveCard]:
    """Collectives to look for and ask to join, by name, with how the caller
    stands to each."""
    filter = CollectiveDirectoryFilter(
        search=search, university_id=university_id, is_verified=is_verified
    )
    return PageV1[CollectiveCard].from_dto(
        await OnboardingService(uow).directory(
            _viewer(user), filter.to_dto(), page_param.to_dto()
        )
    )


@router.get(ONE, responses={**CARD_ERRORS})
async def get_collective_card(
    collective_id: UUID, user: UserJWTDep, uow: OnboardingUOWDep
) -> CollectiveCard:
    return CollectiveCard.from_dto(
        await OnboardingService(uow).card(_viewer(user), collective_id)
    )


@router.post(f"{ONE}/onboarding", responses={**REQUEST_ERRORS})
async def request_onboarding(
    collective_id: UUID,
    body: OnboardingRequestCreate,
    user: UserJWTDep,
    uow: OnboardingUOWDep,
) -> OnboardingDetail:
    """The caller asks to join a confirmed collective that takes requests. Not for
    its leader, a member or a former member (the leader brings them back)."""
    return OnboardingDetail.from_dto(
        await OnboardingService(uow).request(_viewer(user), collective_id, body.comment)
    )


@router.post(f"{ONE}/invites", responses={**INVITE_ERRORS})
async def invite_to_collective(
    collective_id: UUID,
    body: OnboardingInviteCreate,
    user: UserJWTDep,
    uow: OnboardingUOWDep,
) -> OnboardingDetail:
    """The leader of a confirmed collective invites a person who has an account;
    a person who takes no invitations is `ONBOARDING_UNAVAILABLE`, as is one
    without an account."""
    return OnboardingDetail.from_dto(
        await OnboardingService(uow).invite(
            _viewer(user), collective_id, body.person_id, body.comment
        )
    )


@router.get(f"{ONE}/intake", responses={**INTAKE_ERRORS})
async def get_collective_intake(
    collective_id: UUID, user: UserJWTDep, uow: OnboardingUOWDep
) -> CollectiveIntake:
    return CollectiveIntake.from_dto(
        await OnboardingService(uow).collective_intake(_viewer(user), collective_id)
    )


@router.put(f"{ONE}/intake", responses={**INTAKE_ERRORS})
async def put_collective_intake(
    collective_id: UUID,
    body: CollectiveIntakeWrite,
    user: UserJWTDep,
    uow: OnboardingUOWDep,
) -> CollectiveIntake:
    """Closes or opens the collective for requests; invitations still go."""
    return CollectiveIntake.from_dto(
        await OnboardingService(uow).collective_intake(
            _viewer(user), collective_id, body.is_open
        )
    )
