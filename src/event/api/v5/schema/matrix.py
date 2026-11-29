import datetime
from typing import Any, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.schema.v1.mixin.dto import FromDTOMixinV1
from event.api.v1.schema.role import RoleRead
from event.api.v2.schema.attendance import AttendanceReadV2
from event.api.v2.schema.feed import decode_cursor, encode_cursor
from event.api.v2.schema.matrix import CollectiveEvent
from event.api.v4.schema.settings import (
    MAX_ROSTER_LIMIT,
    RosterRow,
    decode_roster_cursor,
)
from event.api.v5.schema.roster import ORDER_DESCRIPTION, encoded
from event.dto.feed import EventKeyDTO, FeedDirection
from event.dto.roster import MatrixPageParamsDTO, MemberPageQueryDTO, RosterOrder


class MatrixPageParams(BaseModel):
    """A window of events (as in v2) against a page of members."""

    direction: FeedDirection = Field(
        default=FeedDirection.around,
        description=(
            "As in the feed: `around` a day, or the next events `past` / `future` "
            "of `cursor`. Ignored when both ends of a range are given."
        ),
    )
    anchor: datetime.date | None = Field(
        default=None, description="Today when omitted."
    )
    cursor: str | None = None
    limit: int = Field(default=20, ge=1, le=50, description="Events per side.")
    date_from: datetime.date | None = Field(
        default=None,
        description="With `date_to`: every event of the range (500 at most).",
    )
    date_to: datetime.date | None = None

    member_limit: int = Field(default=50, ge=1, le=MAX_ROSTER_LIMIT)
    member_cursor: str | None = Field(
        default=None, description="`next_member_cursor` of the previous answer."
    )
    search: str | None = Field(
        default=None, max_length=100, description="A part of a member's name or role."
    )
    is_active: bool | None = Field(
        default=None,
        description="Only the active or only the former members; both when omitted.",
    )
    role_id: list[UUID] | None = Field(
        default=None,
        max_length=MAX_ROSTER_LIMIT,
        description="Only the members holding one of these roles, and those "
        "without any role.",
    )
    order: RosterOrder = Field(
        default=RosterOrder.COLLECTIVE, description=ORDER_DESCRIPTION
    )
    role_order: list[UUID] = Field(
        default_factory=list[UUID],
        max_length=MAX_ROSTER_LIMIT,
        description="The roles in the reader's order, for `order=roles`.",
    )

    @field_validator("member_cursor")
    @classmethod
    def _member_cursor(cls, value: str | None) -> str | None:
        if value is not None:
            decode_roster_cursor(value)
        return value

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.cursor is not None:
            decode_cursor(self.cursor)
        if (self.date_from is None) != (self.date_to is None):
            raise ValueError("date_from and date_to go together")
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from is after date_to")
        return self

    def to_dto(self) -> MatrixPageParamsDTO:
        return MatrixPageParamsDTO(
            members=MemberPageQueryDTO(
                limit=self.member_limit,
                cursor=None
                if self.member_cursor is None
                else decode_roster_cursor(self.member_cursor),
                search=self.search.strip() or None if self.search else None,
                is_active=self.is_active,
                role_ids=self.role_id,
                order=self.order,
                role_order=self.role_order,
            ),
            direction=self.direction,
            anchor=self.anchor,
            cursor=decode_cursor(self.cursor) if self.cursor else None,
            limit=self.limit,
            date_from=self.date_from,
            date_to=self.date_to,
        )


class AttendanceMatrixPage(FromDTOMixinV1, BaseModel):
    """A page of members against a window of events: `attendances` are the places
    where they cross. Members page by `next_member_cursor`, events by the window's
    cursors, as in v2."""

    roles: list[RoleRead]
    rows: list[RosterRow]
    next_member_cursor: str | None
    events: list[CollectiveEvent] = Field(description="Oldest first, no templates.")
    attendances: list[AttendanceReadV2]
    has_more_past: bool
    has_more_future: bool
    past_cursor: str | None
    future_cursor: str | None

    model_config = ConfigDict(from_attributes=True)

    @field_validator("past_cursor", "future_cursor", mode="before")
    @classmethod
    def _encode(cls, value: Any) -> Any:
        return encode_cursor(value) if isinstance(value, EventKeyDTO) else value

    @field_validator("next_member_cursor", mode="before")
    @classmethod
    def _encode_members(cls, value: Any) -> Any:
        return encoded(value)
