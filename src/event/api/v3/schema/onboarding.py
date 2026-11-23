import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from core.schema.v1.mixin.dto import FromDTOMixinV1, ToDTOMixinV1
from event.dto.onboarding import OnboardingFilterDTO
from event.enum.onboarding import (
    OnboardingEntryKind,
    OnboardingSide,
    OnboardingStatus,
)

TEXT_MAX = 1000


def _not_blank(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("must not be blank")
    return stripped


def _optional(value: str | None) -> str | None:
    if value is None:
        return None
    return value.strip() or None


Text = Annotated[str, Field(max_length=TEXT_MAX), AfterValidator(_not_blank)]
Comment = Annotated[
    str | None, Field(default=None, max_length=TEXT_MAX), AfterValidator(_optional)
]


class OnboardingPerson(FromDTOMixinV1, BaseModel):
    id: UUID
    surname: str
    name: str
    patronymic: str | None = None

    model_config = ConfigDict(from_attributes=True)


class OnboardingEntry(FromDTOMixinV1, BaseModel):
    id: UUID
    kind: OnboardingEntryKind = Field(
        description="`message`, or the decision that moved the status."
    )
    author_side: OnboardingSide
    author_person_id: UUID | None = Field(description="None for the system.")
    body: str | None
    created_at: datetime.datetime

    model_config = ConfigDict(from_attributes=True)


class OnboardingRead(FromDTOMixinV1, BaseModel):
    id: UUID
    collective_id: UUID
    collective_name: str
    person: OnboardingPerson = Field(description="The candidate.")
    status: OnboardingStatus
    opened_by: OnboardingSide
    awaiting: OnboardingSide | None = Field(
        description="The side whose answer it waits for; none once closed."
    )
    my_side: OnboardingSide | None = Field(
        description="The caller's side; none for a superuser who only reads."
    )
    expires_at: datetime.datetime
    closed_at: datetime.datetime | None
    member_id: UUID | None = Field(description="The member made by the acceptance.")
    created_at: datetime.datetime
    edited_at: datetime.datetime | None
    last_entry: OnboardingEntry | None = None

    model_config = ConfigDict(from_attributes=True)


class OnboardingActions(FromDTOMixinV1, BaseModel):
    accept: bool
    decline: bool
    withdraw: bool
    message: bool
    report: bool

    model_config = ConfigDict(from_attributes=True)


class OnboardingDetail(FromDTOMixinV1, BaseModel):
    onboarding: OnboardingRead
    entries: list[OnboardingEntry] = Field(description="The feed, oldest first.")
    actions: OnboardingActions = Field(description="What the caller may do now.")

    model_config = ConfigDict(from_attributes=True)


class OnboardingRequestCreate(BaseModel):
    comment: Comment = None
    consent: bool = Field(
        default=False,
        description="The candidate agrees to the collective's data policy in force "
        "now; it is recorded once they are a member. Ignored for the leader.",
    )


class OnboardingInviteCreate(BaseModel):
    person_id: UUID = Field(description="A person who has an account.")
    comment: Comment = None


class OnboardingDecision(BaseModel):
    comment: Comment = None


class OnboardingAcceptance(OnboardingDecision):
    consent: bool = Field(
        default=False,
        description="The candidate agrees to the collective's data policy in force "
        "now; it is recorded once they are a member. Ignored for the leader.",
    )


class OnboardingMessageCreate(BaseModel):
    body: Text


class OnboardingReportCreate(BaseModel):
    reason: Text


class OnboardingFilter(ToDTOMixinV1, BaseModel):
    __dto_cls__ = OnboardingFilterDTO

    status: list[OnboardingStatus] | None = Field(
        default=None, description="Repeat the key for several."
    )
    collective_id: UUID | None = None
    person_id: UUID | None = None
    side: OnboardingSide | None = Field(
        default=None,
        description="`candidate`: the caller's own; `leader`: of the collectives "
        "the caller leads. Superusers see all.",
    )


class OnboardingReportRead(FromDTOMixinV1, BaseModel):
    id: UUID
    onboarding_id: UUID
    collective_id: UUID
    collective_name: str | None
    person_id: UUID
    reporter_person_id: UUID
    reporter_side: OnboardingSide
    reason: str
    created_at: datetime.datetime

    model_config = ConfigDict(from_attributes=True)


class CollectiveIntake(FromDTOMixinV1, BaseModel):
    collective_id: UUID
    is_open: bool = Field(description="Whether the collective takes requests.")

    model_config = ConfigDict(from_attributes=True)


class CollectiveIntakeWrite(BaseModel):
    is_open: bool


class PersonIntake(FromDTOMixinV1, BaseModel):
    accepts_invites: bool = Field(
        description="Off: leaders cannot invite the person; they are not told why."
    )

    model_config = ConfigDict(from_attributes=True)


class PersonIntakeWrite(BaseModel):
    accepts_invites: bool
