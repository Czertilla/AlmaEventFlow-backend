import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.schema.v1.mixin.dto import FromDTOMixinV1
from event.api.v2.schema.collective_profile import (
    CollectiveAttendanceSummary,
    CollectiveDay,
    CollectiveEventItem,
    CollectiveInfo,
    CollectiveMemberItem,
)
from event.api.v2.schema.member_profile import (
    AttendanceByMonth,
    AttendanceByType,
    MemberProfileParams,
)
from event.api.v4.schema.settings import MAX_ROSTER_LIMIT, decode_roster_cursor
from event.api.v5.schema.roster import encoded
from event.dto.roster import ProfileMemberOrder, ProfileMembersQueryDTO


class CollectiveProfileSummary(FromDTOMixinV1, BaseModel):
    """The collective's card and its counts for the period; the members are read
    page by page (`/profile/members`)."""

    collective: CollectiveInfo
    can_manage: bool = Field(
        description="The caller leads the collective (or is a superuser)."
    )
    date_from: datetime.date
    date_to: datetime.date
    years: list[int] = Field(
        description="Years with events of the collective, newest first, any period."
    )
    summary: CollectiveAttendanceSummary
    by_type: list[AttendanceByType]
    by_month: list[AttendanceByMonth]
    days: list[CollectiveDay] = Field(
        description="One entry per day with events, oldest first."
    )
    events: list[CollectiveEventItem] = Field(description="Newest first.")
    member_total: int = Field(
        description="How many members the member list holds for the period."
    )

    model_config = ConfigDict(from_attributes=True)


class ProfileMembersParams(MemberProfileParams):
    limit: int = Field(default=50, ge=1, le=MAX_ROSTER_LIMIT)
    cursor: str | None = Field(
        default=None, description="`next_cursor` of the previous answer, as given."
    )
    search: str | None = Field(
        default=None, max_length=100, description="A part of the name or of a role."
    )
    order: ProfileMemberOrder = Field(
        default=ProfileMemberOrder.NAME,
        description="`name`; `rate`: the best attendance first, then the most "
        "places; `collective`: the collective's `member_sort`. Former members last.",
    )

    @field_validator("cursor")
    @classmethod
    def _cursor(cls, value: str | None) -> str | None:
        if value is not None:
            decode_roster_cursor(value)
        return value

    def to_dto(self) -> ProfileMembersQueryDTO:
        return ProfileMembersQueryDTO(
            limit=self.limit,
            date_from=self.date_from,
            date_to=self.date_to,
            cursor=None if self.cursor is None else decode_roster_cursor(self.cursor),
            search=self.search.strip() or None if self.search else None,
            order=self.order,
        )


class ProfileMembersPage(FromDTOMixinV1, BaseModel):
    """The active members and the former ones with places in the period."""

    date_from: datetime.date
    date_to: datetime.date
    rows: list[CollectiveMemberItem]
    next_cursor: str | None

    model_config = ConfigDict(from_attributes=True)

    @field_validator("next_cursor", mode="before")
    @classmethod
    def _encode(cls, value: Any) -> Any:
        return encoded(value)
