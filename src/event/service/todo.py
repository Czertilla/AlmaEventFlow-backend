from collections.abc import Sequence
from logging import getLogger
from uuid import UUID

from core.broker.rpc import rpc_call
from core.enum.profile import ConsentState
from core.enum.rpc import NotifyRPC, ProfileRPC
from core.schema.message.notify import ChannelIssuesRequest, ChannelIssuesResponse
from core.schema.message.profile import (
    ConsentTodoData,
    ConsentTodoRequest,
    ConsentTodoResponse,
    MembershipData,
    PolicyFieldData,
)
from core.service.base import BaseService
from event.dto.feed import ViewerContextDTO
from event.dto.member_profile import ProfileViewerDTO
from event.dto.todo import (
    ChannelTodoDTO,
    ConsentTodoDTO,
    FillFieldsTodoDTO,
    TodoFieldDTO,
    TodoItemDTO,
    TodoKind,
    TodoListDTO,
)
from event.service.feed import FeedService
from event.service.onboarding import OnboardingService
from event.uow.onboarding import TodoUOW

logger = getLogger(__name__)

RPC_TIMEOUT_S = 2.0


async def consent_todo(
    person_id: UUID, memberships: Sequence[MembershipData]
) -> list[ConsentTodoData]:
    """What profile says the person owes the collectives they actively belong to:
    a consent to the latest policy, fields to fill. No retry, no cache."""
    if not memberships:
        return []
    response = await rpc_call(
        ProfileRPC.CONSENT_TODO,
        ConsentTodoRequest(person_id=person_id, memberships=list(memberships)),
        ConsentTodoResponse,
        timeout_s=RPC_TIMEOUT_S,
    )
    return response.items


def _fields(items: Sequence[PolicyFieldData]) -> list[TodoFieldDTO]:
    return [
        TodoFieldDTO(key=item.key, label=item.label, optional=item.optional)
        for item in items
    ]


def _consent_items(found: Sequence[ConsentTodoData]) -> list[TodoItemDTO]:
    items: list[TodoItemDTO] = []
    for item in found:
        if item.state != ConsentState.CURRENT:
            items.append(
                TodoItemDTO(
                    id=f"consent:{item.collective_id}:{item.policy_id}",
                    kind=TodoKind.CONSENT,
                    collective_id=item.collective_id,
                    collective_name=item.collective_name,
                    consent=ConsentTodoDTO(
                        policy_id=item.policy_id,
                        version=item.version,
                        state=item.state,
                        comment=item.comment,
                        text=item.text,
                        text_hash=item.text_hash,
                        fields=_fields(item.fields),
                    ),
                )
            )
        if item.missing_fields:
            items.append(
                TodoItemDTO(
                    id=f"fill_fields:{item.collective_id}",
                    kind=TodoKind.FILL_FIELDS,
                    collective_id=item.collective_id,
                    collective_name=item.collective_name,
                    fill=FillFieldsTodoDTO(fields=_fields(item.missing_fields)),
                )
            )
    return items


async def _channel_items(user_id: UUID) -> list[TodoItemDTO]:
    """Channels notify reports as broken for the account (a blocked bot)."""
    response = await rpc_call(
        NotifyRPC.CHANNEL_ISSUES,
        ChannelIssuesRequest(user_id=user_id),
        ChannelIssuesResponse,
        timeout_s=RPC_TIMEOUT_S,
    )
    return [
        TodoItemDTO(
            id=f"channel:{issue.transport}",
            kind=TodoKind.CHANNEL,
            channel=ChannelTodoDTO(
                transport=issue.transport.value,
                label=issue.label,
                family=issue.family.value,
                state=issue.state.value,
            ),
        )
        for issue in response.items
    ]


class TodoService(BaseService[TodoUOW]):
    """Everything a person has to do, in one answer: places to mark, policies of
    their collectives to agree to, fields those policies need, onboardings that
    wait for their answer. A source that does not answer leaves its kind in
    `unavailable` instead of failing the list."""

    async def todo(
        self, viewer: ProfileViewerDTO, user_id: UUID | None = None
    ) -> TodoListDTO:
        feed = FeedService(self.uow)
        async with self.uow:
            context = await feed._context(viewer)  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
            member_ids = [c.member_id for c in context.collectives if c.member_id]
            event_ids = await self.uow.view.pending_event_ids(member_ids)
            rows = await self.uow.view.by_ids(viewer, event_ids)
            order = {event_id: i for i, event_id in enumerate(event_ids)}
            rows = sorted(rows, key=lambda row: order[row.id])
            cards = await feed._cards(rows, context)  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
        onboardings = await OnboardingService(self.uow).awaiting(viewer)
        items = [
            TodoItemDTO(
                id=f"attendance:{card.id}", kind=TodoKind.ATTENDANCE, event=card
            )
            for card in cards
        ]
        items.extend(
            TodoItemDTO(
                id=f"onboarding:{onboarding.id}",
                kind=TodoKind.ONBOARDING,
                collective_id=onboarding.collective_id,
                collective_name=onboarding.collective_name,
                onboarding=onboarding,
            )
            for onboarding in onboardings
        )
        unavailable: list[TodoKind] = []
        try:
            items.extend(_consent_items(await self._consents(viewer, context)))
        except Exception:
            logger.exception(
                "The profile service did not answer %s", ProfileRPC.CONSENT_TODO
            )
            unavailable.extend((TodoKind.CONSENT, TodoKind.FILL_FIELDS))
        if user_id is not None:
            try:
                items.extend(await _channel_items(user_id))
            except Exception:
                logger.exception(
                    "The notify service did not answer %s", NotifyRPC.CHANNEL_ISSUES
                )
                unavailable.append(TodoKind.CHANNEL)
        return TodoListDTO(items=items, unavailable=unavailable)

    @staticmethod
    async def _consents(
        viewer: ProfileViewerDTO, context: ViewerContextDTO
    ) -> list[ConsentTodoData]:
        if viewer.person_id is None:
            return []
        memberships = [
            MembershipData(collective_id=c.id, activated_at=c.member_activated_at)
            for c in context.collectives
            if c.member_id
            and c.member_is_active
            and not c.is_principal
            and c.member_activated_at is not None
        ]
        return await consent_todo(viewer.person_id, memberships)
