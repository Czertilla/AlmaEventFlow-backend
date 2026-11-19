from profile.dependency._uow import UOWDep
from profile.uow.person import PersonUOW

from fastapi import Depends

from core.broker.kafka import KafkaRouter
from core.broker.rpc import rpc_respond
from core.enum.rpc import ProfileRPC
from core.schema.message.core import Ack, MQResponse
from core.schema.message.profile import (
    LinkAccountRequest,
    PersonAccountsRequest,
    PersonAccountsResponse,
)

router = KafkaRouter()

PersonUOWDep = Depends(UOWDep(PersonUOW))


@router.subscriber(ProfileRPC.LINK_ACCOUNT)
async def on_link_account(
    request: LinkAccountRequest, uow: PersonUOW = PersonUOWDep
) -> MQResponse[Ack]:
    from profile.service.account import PersonAccountService

    async def _call() -> Ack:
        await PersonAccountService(uow).link(
            request.user_id,
            request.person_id,
            replace=request.replace,
            source=request.source,
            actor_id=request.actor_id,
        )
        return Ack()

    return await rpc_respond(_call())


@router.subscriber(ProfileRPC.PERSON_ACCOUNTS)
async def on_person_accounts(
    request: PersonAccountsRequest, uow: PersonUOW = PersonUOWDep
) -> MQResponse[PersonAccountsResponse]:
    from profile.service.account import PersonAccountService

    async def _call() -> PersonAccountsResponse:
        linked = await PersonAccountService(uow).linked(request.person_ids)
        return PersonAccountsResponse(person_ids=linked)

    return await rpc_respond(_call())
