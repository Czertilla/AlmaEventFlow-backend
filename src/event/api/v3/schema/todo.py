from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from core.enum.profile import ConsentState
from core.schema.v1.mixin.dto import FromDTOMixinV1
from event.api.v2.schema.feed import EventCard
from event.api.v3.schema.onboarding import OnboardingRead


class TodoKind(StrEnum):
    """A kind of thing a person has to do. A new kind is a value here, its payload
    on `TodoItemDTO` and the source that fills it in `TodoService`."""

    ATTENDANCE = "attendance"
    CONSENT = "consent"
    FILL_FIELDS = "fill_fields"
    ONBOARDING = "onboarding"


class TodoField(FromDTOMixinV1, BaseModel):
    key: str
    label: str
    optional: bool = Field(
        default=False,
        description="The person may have none and say so "
        "(`POST /profile/v3/profiles/my/absent-fields`).",
    )

    model_config = ConfigDict(from_attributes=True)


class ConsentTodo(FromDTOMixinV1, BaseModel):
    policy_id: UUID
    version: int
    state: ConsentState = Field(
        description="`consent_missing`: no valid consent (none yet, revoked, or given "
        "before the member came back); `consent_outdated`: a newer version."
    )
    comment: str | None
    text: str = Field(description="What the member agrees to.")
    text_hash: str = Field(description="SHA-256 of `text`, to send back on consent.")
    fields: list[TodoField]

    model_config = ConfigDict(from_attributes=True)


class FillFieldsTodo(FromDTOMixinV1, BaseModel):
    fields: list[TodoField] = Field(
        description="Fields the member agreed to share and has no value for."
    )

    model_config = ConfigDict(from_attributes=True)


class TodoItem(FromDTOMixinV1, BaseModel):
    id: str = Field(description="Stable while the thing stays to do.")
    kind: TodoKind
    collective_id: UUID | None = None
    collective_name: str | None = None
    event: EventCard | None = Field(default=None, description="`attendance` only.")
    consent: ConsentTodo | None = Field(default=None, description="`consent` only.")
    fill: FillFieldsTodo | None = Field(default=None, description="`fill_fields` only.")
    onboarding: OnboardingRead | None = Field(
        default=None,
        description="`onboarding` only: a request to a collective the caller leads "
        "or an invitation to the caller, waiting for their answer.",
    )

    model_config = ConfigDict(from_attributes=True)


class TodoList(FromDTOMixinV1, BaseModel):
    items: list[TodoItem]
    unavailable: list[TodoKind] = Field(
        description="Kinds that could not be worked out now (a service did not "
        "answer); the client keeps what it showed for them."
    )

    model_config = ConfigDict(from_attributes=True)
