from uuid import UUID

from fastapi import APIRouter

from core.dependencies.auth import UserJWTDep
from event.api.v4.docs import REMINDER_READ, REMINDER_SEND
from event.api.v4.router.settings import viewer_of
from event.api.v4.schema.reminder import ReminderPending, ReminderSend, ReminderSent
from event.dependency.settings import AutomationUOWDep
from event.service.automation import ReminderService

router = APIRouter(prefix="/collectives", tags=["collective-settings"])

ONE = "/{collective_id:uuid}/reminders"


@router.get(f"{ONE}/pending", responses={**REMINDER_READ})
async def get_pending_reminders(
    collective_id: UUID,
    user: UserJWTDep,
    uow: AutomationUOWDep,
    event_id: UUID | None = None,
) -> ReminderPending:
    """How many active members owe each kind; for the leader and superusers."""
    return ReminderPending.from_dto(
        await ReminderService(uow).pending(collective_id, viewer_of(user), event_id)
    )


@router.post(ONE, responses={**REMINDER_SEND})
async def send_reminders(
    collective_id: UUID,
    data: ReminderSend,
    user: UserJWTDep,
    uow: AutomationUOWDep,
) -> ReminderSent:
    """Reminds everyone who owes the kind now, each in person, then rings again
    only after the cooldown (429 with Retry-After)."""
    return ReminderSent(
        sent=await ReminderService(uow).send_now(
            collective_id, viewer_of(user), data.kind, data.event_id
        )
    )
