from dataclasses import dataclass, field
from enum import StrEnum
from uuid import UUID

from core.enum.profile import ConsentState
from event.dto.feed import EventCardDTO
from event.dto.onboarding import OnboardingDTO


class TodoKind(StrEnum):
    """A kind of thing a person has to do. A new kind is a value here, its payload
    on `TodoItemDTO` and the source that fills it in `TodoService`."""

    ATTENDANCE = "attendance"
    CONSENT = "consent"
    FILL_FIELDS = "fill_fields"
    ONBOARDING = "onboarding"
    CHANNEL = "channel"


@dataclass(frozen=True, slots=True)
class TodoFieldDTO:
    key: str
    label: str
    optional: bool = False


@dataclass(frozen=True, slots=True)
class ConsentTodoDTO:
    policy_id: UUID
    version: int
    state: ConsentState
    comment: str | None
    text: str
    text_hash: str
    fields: list[TodoFieldDTO]


@dataclass(frozen=True, slots=True)
class FillFieldsTodoDTO:
    fields: list[TodoFieldDTO]


@dataclass(frozen=True, slots=True)
class ChannelTodoDTO:
    transport: str
    label: str
    family: str
    state: str


@dataclass(frozen=True, slots=True)
class TodoItemDTO:
    id: str
    kind: TodoKind
    collective_id: UUID | None = None
    collective_name: str | None = None
    event: EventCardDTO | None = None
    consent: ConsentTodoDTO | None = None
    fill: FillFieldsTodoDTO | None = None
    onboarding: OnboardingDTO | None = None
    channel: ChannelTodoDTO | None = None


@dataclass(frozen=True, slots=True)
class TodoListDTO:
    items: list[TodoItemDTO]
    unavailable: list[TodoKind] = field(default_factory=list[TodoKind])
