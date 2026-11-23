from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from core.dependencies.auth import SuperUserJWTDep, UserJWTDep
from core.schema.error import auth_responses
from core.schema.user import UserJWT
from core.schema.v1.pagination import PageParamV1, PageV1
from event.api.v3.docs import (
    DECISION_ERRORS,
    MESSAGE_ERRORS,
    READ_ERRORS,
    REPORT_ERRORS,
)
from event.api.v3.schema.onboarding import (
    OnboardingAcceptance,
    OnboardingDecision,
    OnboardingDetail,
    OnboardingFilter,
    OnboardingMessageCreate,
    OnboardingRead,
    OnboardingReportCreate,
    OnboardingReportRead,
)
from event.dependency.onboarding import OnboardingUOWDep
from event.dto.member_profile import ProfileViewerDTO
from event.dto.onboarding import PolicyConsentDTO
from event.enum.onboarding import OnboardingSide, OnboardingStatus
from event.service.onboarding import OnboardingService

router = APIRouter(tags=["onboarding"])

ONE = "/onboardings/{onboarding_id:uuid}"


def _viewer(user: UserJWT) -> ProfileViewerDTO:
    return ProfileViewerDTO(person_id=user.person_id, is_superuser=user.is_superuser)


def policy_consent(
    agreed: bool, user: UserJWT, user_agent: str | None
) -> PolicyConsentDTO | None:
    return PolicyConsentDTO(user_id=user.id, user_agent=user_agent) if agreed else None


@router.get("/onboardings", responses={**auth_responses()})
async def get_onboardings(
    user: UserJWTDep,
    uow: OnboardingUOWDep,
    status: Annotated[
        list[OnboardingStatus] | None, Query(description="Repeat the key for several.")
    ] = None,
    collective_id: UUID | None = None,
    person_id: UUID | None = None,
    side: Annotated[
        OnboardingSide | None,
        Query(
            description="`candidate`: the caller's own; `leader`: of the collectives "
            "the caller leads. Superusers see all."
        ),
    ] = None,
    page_param: PageParamV1 = Depends(PageParamV1),
) -> PageV1[OnboardingRead]:
    """The caller's onboardings, as a candidate and as the leader of their
    collectives, the latest changed first; superusers see all."""
    filter = OnboardingFilter(
        status=status, collective_id=collective_id, person_id=person_id, side=side
    )
    return PageV1[OnboardingRead].from_dto(
        await OnboardingService(uow).search(
            _viewer(user), filter.to_dto(), page_param.to_dto()
        )
    )


@router.get(ONE, responses={**READ_ERRORS})
async def get_onboarding(
    onboarding_id: UUID, user: UserJWTDep, uow: OnboardingUOWDep
) -> OnboardingDetail:
    """The onboarding with its whole feed and what the caller may do now; for
    its candidate, the leader of its collective and superusers."""
    return OnboardingDetail.from_dto(
        await OnboardingService(uow).read(_viewer(user), onboarding_id)
    )


@router.post(f"{ONE}/accept", responses={**DECISION_ERRORS})
async def accept_onboarding(
    onboarding_id: UUID,
    body: OnboardingAcceptance,
    user: UserJWTDep,
    uow: OnboardingUOWDep,
    user_agent: Annotated[str | None, Header()] = None,
) -> OnboardingDetail:
    """The awaited side agrees and the candidate becomes a member; a repeated
    acceptance answers the same onboarding and makes no second member. The
    candidate's `consent`, given here or with the request, is recorded by profile
    for the version of the policy in force when it was given."""
    return OnboardingDetail.from_dto(
        await OnboardingService(uow).accept(
            _viewer(user),
            onboarding_id,
            body.comment,
            policy_consent(body.consent, user, user_agent),
        )
    )


@router.post(f"{ONE}/decline", responses={**DECISION_ERRORS})
async def decline_onboarding(
    onboarding_id: UUID,
    body: OnboardingDecision,
    user: UserJWTDep,
    uow: OnboardingUOWDep,
) -> OnboardingDetail:
    """The awaited side refuses. It may open the pair again itself at any time;
    the side that was refused waits for the cooldown."""
    return OnboardingDetail.from_dto(
        await OnboardingService(uow).decline(_viewer(user), onboarding_id, body.comment)
    )


@router.post(f"{ONE}/withdraw", responses={**DECISION_ERRORS})
async def withdraw_onboarding(
    onboarding_id: UUID,
    body: OnboardingDecision,
    user: UserJWTDep,
    uow: OnboardingUOWDep,
) -> OnboardingDetail:
    """The side that opened it changes its mind."""
    return OnboardingDetail.from_dto(
        await OnboardingService(uow).withdraw(
            _viewer(user), onboarding_id, body.comment
        )
    )


@router.post(f"{ONE}/messages", responses={**MESSAGE_ERRORS})
async def write_onboarding_message(
    onboarding_id: UUID,
    body: OnboardingMessageCreate,
    user: UserJWTDep,
    uow: OnboardingUOWDep,
) -> OnboardingDetail:
    """A message of either side while the onboarding is open; limited per hour."""
    return OnboardingDetail.from_dto(
        await OnboardingService(uow).write(_viewer(user), onboarding_id, body.body)
    )


@router.post(f"{ONE}/report", responses={**REPORT_ERRORS})
async def report_onboarding(
    onboarding_id: UUID,
    body: OnboardingReportCreate,
    user: UserJWTDep,
    uow: OnboardingUOWDep,
) -> None:
    """A complaint about the other side, once per onboarding; superusers read it."""
    await OnboardingService(uow).report(_viewer(user), onboarding_id, body.reason)


@router.get("/onboarding-reports", responses={**auth_responses()})
async def get_onboarding_reports(
    user: SuperUserJWTDep,
    uow: OnboardingUOWDep,
    page_param: PageParamV1 = Depends(PageParamV1),
) -> PageV1[OnboardingReportRead]:
    """Complaints of both sides, the latest first."""
    return PageV1[OnboardingReportRead].from_dto(
        await OnboardingService(uow).reports(page_param.to_dto())
    )
