from typing import Any, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.schema.v1.mixin.dto import FromDTOMixinV1
from event.api.v1.schema.role import RoleRead
from event.api.v4.schema.settings import (
    MAX_ROSTER_LIMIT,
    RosterRow,
    decode_roster_cursor,
    encode_roster_cursor,
)
from event.dto.roster import MemberPageQueryDTO, RosterOrder

ORDER_DESCRIPTION = (
    "`collective`: the collective's `member_sort`; `name`: by name; `roles`: by the "
    "first of `role_order` a member holds, then by name. Former members come last."
)


def encoded(value: Any) -> Any:
    if isinstance(value, list):
        return encode_roster_cursor([str(v) for v in cast("list[Any]", value)])
    return value


class MemberPageParams(BaseModel):
    """Which members a page holds, and their order."""

    limit: int = Field(default=50, ge=1, le=MAX_ROSTER_LIMIT)
    cursor: str | None = Field(
        default=None, description="`next_cursor` of the previous answer, as given."
    )
    search: str | None = Field(
        default=None, max_length=100, description="A part of the name or of a role."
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

    @field_validator("cursor")
    @classmethod
    def _cursor(cls, value: str | None) -> str | None:
        if value is not None:
            decode_roster_cursor(value)
        return value

    def members_dto(self, **extra: Any) -> MemberPageQueryDTO:
        return MemberPageQueryDTO(
            limit=self.limit,
            cursor=None if self.cursor is None else decode_roster_cursor(self.cursor),
            search=self.search.strip() or None if self.search else None,
            is_active=self.is_active,
            role_ids=self.role_id,
            order=self.order,
            role_order=self.role_order,
            **extra,
        )


class RosterParamsV5(MemberPageParams):
    member_id: list[UUID] | None = Field(
        default=None,
        max_length=MAX_ROSTER_LIMIT,
        description="Only these members, in the order asked for.",
    )
    not_declared_to: UUID | None = Field(
        default=None,
        description="Only the members without a place in this participation.",
    )

    def to_dto(self) -> MemberPageQueryDTO:
        return self.members_dto(
            member_ids=self.member_id, not_declared_to=self.not_declared_to
        )


class CollectiveRosterPage(FromDTOMixinV1, BaseModel):
    """A page of the roster; `roles` are every role of the collective, by name."""

    collective_id: UUID
    roles: list[RoleRead]
    rows: list[RosterRow]
    next_cursor: str | None

    model_config = ConfigDict(from_attributes=True)

    @field_validator("next_cursor", mode="before")
    @classmethod
    def _encode(cls, value: Any) -> Any:
        return encoded(value)
