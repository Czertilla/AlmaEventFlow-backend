from profile.dependency._uow import UOWDep
from profile.uow.consent import ConsentUOW

from fastapi import Depends

from core.broker.kafka import KafkaRouter
from core.broker.rpc import rpc_respond
from core.enum.rpc import ProfileRPC
from core.schema.message.core import MQResponse
from core.schema.message.profile import (
    CollectivePendingRequest,
    CollectivePendingResponse,
    ConsentTodoData,
    ConsentTodoRequest,
    ConsentTodoResponse,
    OnboardingConsentRequest,
    OnboardingConsentResponse,
    PendingPersonData,
    PolicyFieldData,
)

router = KafkaRouter()

ConsentUOWDep = Depends(UOWDep(ConsentUOW))


@router.subscriber(ProfileRPC.CONSENT_TODO)
async def on_consent_todo(
    request: ConsentTodoRequest, uow: ConsentUOW = ConsentUOWDep
) -> MQResponse[ConsentTodoResponse]:
    from profile.service.collective_policy import CollectivePolicyService

    async def _call() -> ConsentTodoResponse:
        items = await CollectivePolicyService(uow).todo(
            request.person_id,
            {item.collective_id: item.activated_at for item in request.memberships},
        )
        return ConsentTodoResponse(
            items=[
                ConsentTodoData(
                    collective_id=item.collective_id,
                    collective_name=item.policy.collective_name,
                    policy_id=item.policy.id,
                    version=item.policy.version,
                    comment=item.policy.comment,
                    text=item.policy.text,
                    text_hash=item.policy.text_hash,
                    fields=[
                        PolicyFieldData(key=f.key, label=f.label)
                        for f in item.policy.fields
                    ],
                    state=item.state,
                    missing_fields=[
                        PolicyFieldData(key=f.key, label=f.label, optional=f.optional)
                        for f in item.missing_fields
                    ],
                )
                for item in items
            ]
        )

    return await rpc_respond(_call())


@router.subscriber(ProfileRPC.ONBOARDING_CONSENT)
async def on_onboarding_consent(
    request: OnboardingConsentRequest, uow: ConsentUOW = ConsentUOWDep
) -> MQResponse[OnboardingConsentResponse]:
    from profile.service.collective_policy import CollectivePolicyService

    async def _call() -> OnboardingConsentResponse:
        return OnboardingConsentResponse(
            policy_id=await CollectivePolicyService(uow).consent_on_joining(
                request.collective_id,
                request.person_id,
                request.user_id,
                request.user_agent,
                request.agreed_at,
                request.activated_at,
            )
        )

    return await rpc_respond(_call())


@router.subscriber(ProfileRPC.COLLECTIVE_PENDING)
async def on_collective_pending(
    request: CollectivePendingRequest, uow: ConsentUOW = ConsentUOWDep
) -> MQResponse[CollectivePendingResponse]:
    from profile.service.collective_policy import CollectivePolicyService

    async def _call() -> CollectivePendingResponse:
        has_policy, items = await CollectivePolicyService(uow).pending(
            request.collective_id,
            {member.person_id: member.activated_at for member in request.members},
        )
        return CollectivePendingResponse(
            has_policy=has_policy,
            items=[
                PendingPersonData(
                    person_id=person_id,
                    needs_consent=needs_consent,
                    missing_fields=missing,
                )
                for person_id, needs_consent, missing in items
            ],
        )

    return await rpc_respond(_call())
