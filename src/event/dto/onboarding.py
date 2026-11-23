import datetime
from dataclasses import dataclass
from uuid import UUID

from event.enum.onboarding import (
    CollectiveRelation,
    DirectoryOrder,
    OnboardingEntryKind,
    OnboardingSide,
    OnboardingStatus,
)


@dataclass(frozen=True, slots=True)
class PolicyConsentDTO:
    """The candidate agrees to the collective's data policy, from their account."""

    user_id: UUID
    user_agent: str | None = None


@dataclass(frozen=True, slots=True)
class OnboardingPersonDTO:
    id: UUID
    surname: str
    name: str
    patronymic: str | None = None


@dataclass(frozen=True, slots=True)
class OnboardingEntryDTO:
    id: UUID
    kind: OnboardingEntryKind
    author_side: OnboardingSide
    author_person_id: UUID | None
    body: str | None
    created_at: datetime.datetime


@dataclass(frozen=True, slots=True)
class OnboardingDTO:
    id: UUID
    collective_id: UUID
    collective_name: str
    person: OnboardingPersonDTO
    status: OnboardingStatus
    opened_by: OnboardingSide
    awaiting: OnboardingSide | None
    my_side: OnboardingSide | None
    expires_at: datetime.datetime
    closed_at: datetime.datetime | None
    member_id: UUID | None
    created_at: datetime.datetime
    edited_at: datetime.datetime | None
    last_entry: OnboardingEntryDTO | None = None


@dataclass(frozen=True, slots=True)
class OnboardingActionsDTO:
    accept: bool = False
    decline: bool = False
    withdraw: bool = False
    message: bool = False
    report: bool = False


@dataclass(frozen=True, slots=True)
class OnboardingDetailDTO:
    onboarding: OnboardingDTO
    entries: list[OnboardingEntryDTO]
    actions: OnboardingActionsDTO


@dataclass(frozen=True, slots=True)
class OnboardingFilterDTO:
    status: list[OnboardingStatus] | None = None
    collective_id: UUID | None = None
    person_id: UUID | None = None
    side: OnboardingSide | None = None


@dataclass(frozen=True, slots=True)
class OnboardingReportDTO:
    id: UUID
    onboarding_id: UUID
    collective_id: UUID
    collective_name: str | None
    person_id: UUID
    reporter_person_id: UUID
    reporter_side: OnboardingSide
    reason: str
    created_at: datetime.datetime


@dataclass(frozen=True, slots=True)
class CollectiveIntakeDTO:
    collective_id: UUID
    is_open: bool


@dataclass(frozen=True, slots=True)
class PersonIntakeDTO:
    accepts_invites: bool


@dataclass(frozen=True, slots=True)
class CollectiveCardDTO:
    id: UUID
    name: str
    university_id: UUID | None
    university_name: str | None
    is_verified: bool
    principal_id: UUID | None
    member_count: int
    relation: CollectiveRelation
    onboarding_id: UUID | None = None
    can_request: bool = False
    retry_after: datetime.datetime | None = None


@dataclass(frozen=True, slots=True)
class CollectiveDirectoryFilterDTO:
    search: str | None = None
    university_id: UUID | None = None
    is_verified: bool | None = None
    is_open: bool | None = None
    joined: bool | None = None
    order_by: DirectoryOrder = DirectoryOrder.NAME
