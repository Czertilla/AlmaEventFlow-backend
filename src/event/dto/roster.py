import datetime
from dataclasses import dataclass, field
from enum import StrEnum
from uuid import UUID

from event.dto.attendance import AttendanceViewDTO
from event.dto.collective_profile import (
    CollectiveAttendanceSummaryDTO,
    CollectiveDayDTO,
    CollectiveEventItemDTO,
    CollectiveInfoDTO,
    CollectiveMemberItemDTO,
)
from event.dto.collective_settings import JoinedMemberDTO, RosterRowDTO
from event.dto.event_page import PageEventDTO
from event.dto.feed import EventKeyDTO, FeedDirection
from event.dto.matrix import CollectiveEventDTO
from event.dto.member_profile import AttendanceByMonthDTO, AttendanceByTypeDTO
from event.dto.role import RoleDTO
from event.dto.stage import StageDTO
from event.enum.priority import EventPriorityEnumV1


class RosterOrder(StrEnum):
    COLLECTIVE = "collective"
    NAME = "name"
    ROLES = "roles"


class ProfileMemberOrder(StrEnum):
    COLLECTIVE = "collective"
    NAME = "name"
    RATE = "rate"


@dataclass(frozen=True, slots=True)
class MemberPageQueryDTO:
    """Which members a page holds and in which order."""

    limit: int
    cursor: list[str] | None = None
    search: str | None = None
    is_active: bool | None = None
    role_ids: list[UUID] | None = None
    member_ids: list[UUID] | None = None
    order: RosterOrder = RosterOrder.COLLECTIVE
    role_order: list[UUID] = field(default_factory=list[UUID])
    not_declared_to: UUID | None = None


@dataclass(frozen=True, slots=True)
class CollectiveRosterPageDTO:
    collective_id: UUID
    roles: list[RoleDTO]
    rows: list[RosterRowDTO]
    next_cursor: list[str] | None


@dataclass(frozen=True, slots=True)
class MatrixPageParamsDTO:
    members: MemberPageQueryDTO
    direction: FeedDirection = FeedDirection.around
    anchor: datetime.date | None = None
    cursor: EventKeyDTO | None = None
    limit: int = 20
    date_from: datetime.date | None = None
    date_to: datetime.date | None = None


@dataclass(frozen=True, slots=True)
class MatrixPageDTO:
    roles: list[RoleDTO]
    rows: list[RosterRowDTO]
    next_member_cursor: list[str] | None
    events: list[CollectiveEventDTO]
    attendances: list[AttendanceViewDTO]
    has_more_past: bool
    has_more_future: bool
    past_cursor: EventKeyDTO | None
    future_cursor: EventKeyDTO | None


@dataclass(frozen=True, slots=True)
class CollectiveProfileSummaryDTO:
    collective: CollectiveInfoDTO
    can_manage: bool
    date_from: datetime.date
    date_to: datetime.date
    years: list[int]
    summary: CollectiveAttendanceSummaryDTO
    by_type: list[AttendanceByTypeDTO]
    by_month: list[AttendanceByMonthDTO]
    days: list[CollectiveDayDTO]
    events: list[CollectiveEventItemDTO]
    member_total: int


@dataclass(frozen=True, slots=True)
class ProfileMembersQueryDTO:
    limit: int
    date_from: datetime.date | None = None
    date_to: datetime.date | None = None
    cursor: list[str] | None = None
    search: str | None = None
    order: ProfileMemberOrder = ProfileMemberOrder.NAME


@dataclass(frozen=True, slots=True)
class ProfileMembersPageDTO:
    date_from: datetime.date
    date_to: datetime.date
    rows: list[CollectiveMemberItemDTO]
    next_cursor: list[str] | None


@dataclass(frozen=True, slots=True)
class ParticipationSummaryDTO:
    id: UUID
    collective_id: UUID
    collective_name: str
    priority_degree: EventPriorityEnumV1 | None
    is_principal: bool
    is_member: bool
    can_view_attendances: bool
    attended_count: int | None
    total_count: int | None
    unmarked_count: int | None
    unverified_count: int | None
    my_attendance: AttendanceViewDTO | None


@dataclass(frozen=True, slots=True)
class EventPageSummaryDTO:
    event: PageEventDTO
    stages: list[StageDTO]
    participations: list[ParticipationSummaryDTO]
    editable_collective_id: UUID | None


@dataclass(frozen=True, slots=True)
class PlaceRowDTO:
    member: JoinedMemberDTO
    role_id: UUID | None
    attendance: AttendanceViewDTO


@dataclass(frozen=True, slots=True)
class PlacesPageDTO:
    participation_id: UUID
    collective_id: UUID
    rows: list[PlaceRowDTO]
    next_cursor: list[str] | None
