from profile.dependency._uow import UOWDep
from profile.uow.consent import ConsentUOW

from fastapi import Depends

from core.broker.kafka import KafkaRouter
from core.broker.rpc import rpc_respond
from core.enum.rpc import ProfileRPC
from core.schema.message.core import MQResponse
from core.schema.message.profile import (
    ConsentTodoData,
    ConsentTodoRequest,
    ConsentTodoResponse,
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
                    purpose=item.policy.purpose,
                    comment=item.policy.comment,
                    text=item.policy.text,
                    text_hash=item.policy.text_hash,
                    fields=[
                        PolicyFieldData(key=f.key, label=f.label)
                        for f in item.policy.fields
                    ],
                    state=item.state,
                    missing_fields=[
                        PolicyFieldData(key=f.key, label=f.label)
                        for f in item.missing_fields
                    ],
                )
                for item in items
            ]
        )

    return await rpc_respond(_call())
