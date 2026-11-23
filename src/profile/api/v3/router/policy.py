from profile.api.v3.docs import (
    CONSENT_CREATE_ERRORS,
    CONSENT_REVOKE_ERRORS,
    CONSENT_STATE_ERRORS,
    MEMBER_DATA_ERRORS,
    POLICY_CREATE_ERRORS,
    POLICY_EXPORT_ERRORS,
    POLICY_READ_ERRORS,
    REVEAL_ERRORS,
)
from profile.api.v3.schema.policy import (
    CollectivePolicyRead,
    ConsentCreate,
    ConsentStateRead,
    MemberDataRead,
    MyConsentRead,
    PolicyCreate,
    PolicyExportRead,
    RevealedFieldRead,
)
from profile.dependency.consent import (
    ConsentUOWDep,
    PolicyExportLimitDep,
    PublishLimitDep,
    RevealLimitDep,
)
from profile.dependency.viewer import VerifiedViewerDep
from profile.service.collective_policy import CollectivePolicyService
from profile.service.consent_access import ConsentAccessService
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Response, status

from core.schema.error import auth_responses

router = APIRouter(tags=["collective-policies"])

COLLECTIVE = "/collectives/{collective_id}"


@router.get(f"{COLLECTIVE}/policies", responses={**POLICY_READ_ERRORS})
async def get_collective_policies(
    collective_id: UUID, viewer: VerifiedViewerDep, uow: ConsentUOWDep
) -> list[CollectivePolicyRead]:
    """Every version of the collective's policy, the latest first: for its leader,
    its active members and superusers."""
    return [
        CollectivePolicyRead.from_dto(policy)
        for policy in await CollectivePolicyService(uow).versions(collective_id, viewer)
    ]


@router.get(f"{COLLECTIVE}/policy", responses={**auth_responses()})
async def get_collective_policy(
    collective_id: UUID, viewer: VerifiedViewerDep, uow: ConsentUOWDep
) -> CollectivePolicyRead | None:
    """The version in force, for anyone who considers joining; none when the
    collective has no policy."""
    policy = await CollectivePolicyService(uow).latest(collective_id)
    return CollectivePolicyRead.from_dto(policy) if policy else None


@router.post(
    f"{COLLECTIVE}/policies",
    status_code=status.HTTP_201_CREATED,
    responses={**POLICY_CREATE_ERRORS},
)
async def publish_collective_policy(
    collective_id: UUID,
    data: PolicyCreate,
    viewer: VerifiedViewerDep,
    limit: PublishLimitDep,
    uow: ConsentUOWDep,
) -> CollectivePolicyRead:
    """The leader of a confirmed collective publishes the next version: the fields
    it processes and an optional comment. Versions never change; any change of the
    fields or the comment is a new version every active member is asked to agree
    to (`409 POLICY_UNCHANGED` when nothing changed)."""
    return CollectivePolicyRead.from_dto(
        await CollectivePolicyService(uow).publish(collective_id, data.to_dto(), viewer)
    )


@router.get(f"{COLLECTIVE}/consent", responses={**CONSENT_STATE_ERRORS})
async def get_my_consent(
    collective_id: UUID, viewer: VerifiedViewerDep, uow: ConsentUOWDep
) -> ConsentStateRead:
    """The latest version as an active member sees it, and whether their consent
    holds: given no earlier than they last joined, and not revoked since."""
    return ConsentStateRead.from_dto(
        await CollectivePolicyService(uow).state(collective_id, viewer)
    )


@router.post(f"{COLLECTIVE}/consent", responses={**CONSENT_CREATE_ERRORS})
async def give_consent(
    collective_id: UUID,
    data: ConsentCreate,
    viewer: VerifiedViewerDep,
    uow: ConsentUOWDep,
    user_agent: Annotated[str | None, Header()] = None,
) -> ConsentStateRead:
    """Agrees to the latest version as shown: the hash of the text, the time and
    the user agent are kept as the evidence. Agreeing again changes nothing."""
    return ConsentStateRead.from_dto(
        await CollectivePolicyService(uow).consent(
            collective_id, data.to_dto(), viewer, user_agent
        )
    )


@router.post(f"{COLLECTIVE}/consent/revoke", responses={**CONSENT_REVOKE_ERRORS})
async def revoke_consent(
    collective_id: UUID, viewer: VerifiedViewerDep, uow: ConsentUOWDep
) -> ConsentStateRead:
    """Closes the access at once, for every version; the membership stays."""
    return ConsentStateRead.from_dto(
        await CollectivePolicyService(uow).revoke(collective_id, viewer)
    )


@router.get("/consents/my", responses={**auth_responses()})
async def get_my_consents(
    viewer: VerifiedViewerDep, uow: ConsentUOWDep
) -> list[MyConsentRead]:
    """The collectives the caller has answered, with their last word to each."""
    return [
        MyConsentRead.from_dto(item)
        for item in await CollectivePolicyService(uow).mine(viewer)
    ]


@router.get(
    f"{COLLECTIVE}/members/{{person_id}}/data", responses={**MEMBER_DATA_ERRORS}
)
async def get_member_data(
    collective_id: UUID,
    person_id: UUID,
    viewer: VerifiedViewerDep,
    uow: ConsentUOWDep,
) -> MemberDataRead:
    """Which fields of an active member the leader may open; no values."""
    return MemberDataRead.from_dto(
        await ConsentAccessService(uow).member(collective_id, person_id, viewer)
    )


@router.post(
    f"{COLLECTIVE}/members/{{person_id}}/data/{{field_key}}",
    responses={**REVEAL_ERRORS},
)
async def reveal_member_field(
    collective_id: UUID,
    person_id: UUID,
    field_key: str,
    response: Response,
    viewer: VerifiedViewerDep,
    limit: RevealLimitDep,
    uow: ConsentUOWDep,
) -> RevealedFieldRead:
    """One field of one member, open when a valid consent of theirs to any version
    names it. Journaled; the member is told, at most once an hour per leader."""
    revealed = await ConsentAccessService(uow).reveal(
        collective_id, person_id, field_key, viewer
    )
    response.headers["Cache-Control"] = "no-store"
    return RevealedFieldRead.from_dto(revealed)


@router.post(f"{COLLECTIVE}/policy-export", responses={**POLICY_EXPORT_ERRORS})
async def export_collective_policy(
    collective_id: UUID,
    response: Response,
    viewer: VerifiedViewerDep,
    limit: PolicyExportLimitDep,
    uow: ConsentUOWDep,
) -> PolicyExportRead:
    """The active members along the columns of the latest version: a cell is filled
    when a valid consent of the member, of any version, covers its field. Every
    exported member is journaled and told."""
    exported = await ConsentAccessService(uow).export(collective_id, viewer)
    response.headers["Cache-Control"] = "no-store"
    return PolicyExportRead.from_dto(exported)
