from uuid import UUID

from pydantic import BaseModel, Field

from core.schema.v1.mixin.dto import FromDTOMixinV1
from event.dto.collective_settings import ReminderKind


class ReminderPending(FromDTOMixinV1, BaseModel):
    collective_id: UUID
    event_id: UUID | None
    attendance: int = Field(description="Active members with an unmarked place.")
    consent: int | None = Field(
        description="None when the data service did not answer."
    )
    fill_fields: int | None
    has_policy: bool
    cooldown_seconds: dict[ReminderKind, int] = Field(
        description="How long until the bell may ring again, per kind."
    )


class ReminderSend(BaseModel):
    kind: ReminderKind
    event_id: UUID | None = Field(
        default=None, description="Marks: only the places of this event."
    )


class ReminderSent(BaseModel):
    sent: int
