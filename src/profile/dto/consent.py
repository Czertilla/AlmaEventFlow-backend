from dataclasses import dataclass
from datetime import datetime
from profile.dto.access import AccessFieldDTO
from profile.enum.consent import ConsentState
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class PolicyCreateDTO:
    fields: list[str]
    purpose: str
    comment: str | None = None


@dataclass(frozen=True, slots=True)
class PolicyDTO:
    id: UUID
    collective_id: UUID
    collective_name: str
    version: int
    purpose: str
    comment: str | None
    text: str
    text_hash: str
    fields: list[AccessFieldDTO]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ConsentCreateDTO:
    policy_id: UUID
    text_hash: str


@dataclass(frozen=True, slots=True)
class ConsentStateDTO:
    collective_id: UUID
    policy: PolicyDTO | None
    state: ConsentState
    consented_versions: list[int]
    given_at: datetime | None
    empty_fields: list[AccessFieldDTO]


@dataclass(frozen=True, slots=True)
class MyConsentDTO:
    collective_id: UUID
    collective_name: str
    version: int | None
    given_at: datetime | None
    revoked_at: datetime | None
    is_revoked: bool


@dataclass(frozen=True, slots=True)
class MemberFieldDTO:
    key: str
    label: str
    available: bool


@dataclass(frozen=True, slots=True)
class MemberDataDTO:
    collective_id: UUID
    person_id: UUID
    state: ConsentState
    consented_versions: list[int]
    fields: list[MemberFieldDTO]


@dataclass(frozen=True, slots=True)
class RevealedFieldDTO:
    key: str
    label: str
    values: list[Any]
    policy_version: int


@dataclass(frozen=True, slots=True)
class ConsentSubjectDTO:
    person_id: UUID
    records: list[dict[str, Any]]
    reason: ConsentState | None
    missing_fields: list[str]


@dataclass(frozen=True, slots=True)
class PolicyExportDTO:
    policy_id: UUID
    version: int
    exported_at: datetime
    fields: list[AccessFieldDTO]
    subjects: list[ConsentSubjectDTO]


@dataclass(frozen=True, slots=True)
class ConsentTodoDTO:
    collective_id: UUID
    policy: PolicyDTO
    state: ConsentState
    missing_fields: list[AccessFieldDTO]
