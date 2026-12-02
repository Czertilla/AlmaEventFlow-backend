import base64
import datetime
import json
from typing import Any, cast
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from core.schema.v1.mixin.dto import FromDTOMixinV1
from event.api.v1.schema.role import RolePreview
from event.api.v2.schema.member_profile import MemberPerson
from event.dto.collective_settings import (
    AutoStatus,
    JoinedRosterDTO,
    RoleDuplicates,
    RosterQueryDTO,
    SortKey,
    StatusAnchor,
    StatusCondition,
    WithoutRole,
)


class ReminderRule(BaseModel):
    enabled: bool
    interval_hours: int = Field(
        ge=1, le=720, description="How often one person is reminded."
    )
    after_hours: int = Field(
        ge=0, le=720, description="Marks: how long after the end of an event to wait."
    )


class Reminders(BaseModel):
    attendance: ReminderRule
    consent: ReminderRule
    fill_fields: ReminderRule


class StatusRule(BaseModel):
    from_status: AutoStatus
    to_status: AutoStatus
    anchor: StatusAnchor = StatusAnchor.FIRST_STAGE_START
    offset_minutes: int = Field(
        default=0,
        ge=-43200,
        le=43200,
        description="Before (negative) or after the anchor; an event without "
        "stages counts from midnight of its date.",
    )
    condition: StatusCondition = StatusCondition.NONE


class MemberSort(BaseModel):
    keys: list[SortKey] = Field(min_length=1, max_length=3)
    role_order: list[UUID] = Field(max_length=100)
    exclude_roles: list[UUID] = Field(max_length=100)
    duplicates: RoleDuplicates = Field(
        description="A member with several roles: under the first one or under each."
    )
    without_role: WithoutRole
    reset_on_return: bool = Field(
        default=False,
        description="The join date of a member who came back is the day of the return, "
        "not the first one.",
    )


class CollectiveSettings(BaseModel):
    reminders: Reminders
    status_rules: list[StatusRule] = Field(max_length=10)
    member_sort: MemberSort


class CollectiveSettingsRead(FromDTOMixinV1, BaseModel):
    collective_id: UUID
    settings: CollectiveSettings
    revision: int
    can_manage: bool
    edited_at: datetime.datetime | None


class SettingsChange(FromDTOMixinV1, BaseModel):
    """One saved change: the whole settings before and after it."""

    revision: int
    created_at: datetime.datetime
    author_person_id: UUID | None = Field(
        description="Who saved it; the client shows the name as far as it may."
    )
    by_superuser: bool = Field(description="Saved by the administration.")
    preset_id: UUID | None = Field(
        description="The preset applied, if it was one; it may be deleted since."
    )
    preset_title: str | None = Field(description="Its title when it was applied.")
    before: CollectiveSettings
    after: CollectiveSettings


class SettingsHistory(FromDTOMixinV1, BaseModel):
    collective_id: UUID
    items: list[SettingsChange] = Field(description="Newest first.")
    next_cursor: int | None = Field(
        description="`before` of the next page; none when this is the last."
    )


class SettingsHistoryParams(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)
    before: int | None = Field(
        default=None, ge=1, description="Only the changes older than this revision."
    )


class ReminderRulePatch(BaseModel):
    enabled: bool | None = None
    interval_hours: int | None = Field(default=None, ge=1, le=720)
    after_hours: int | None = Field(default=None, ge=0, le=720)


class RemindersPatch(BaseModel):
    attendance: ReminderRulePatch | None = None
    consent: ReminderRulePatch | None = None
    fill_fields: ReminderRulePatch | None = None


class MemberSortPatch(BaseModel):
    keys: list[SortKey] | None = Field(default=None, min_length=1, max_length=3)
    role_order: list[UUID] | None = Field(default=None, max_length=100)
    exclude_roles: list[UUID] | None = Field(default=None, max_length=100)
    duplicates: RoleDuplicates | None = None
    without_role: WithoutRole | None = None
    reset_on_return: bool | None = None


class CollectiveSettingsPatch(BaseModel):
    """A part of the settings: what is left out stays as it is, a list replaces."""

    reminders: RemindersPatch | None = None
    status_rules: list[StatusRule] | None = Field(default=None, max_length=10)
    member_sort: MemberSortPatch | None = None

    def fragment(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_unset=True, exclude_none=True)


MAX_ROSTER_LIMIT = 200


def encode_roster_cursor(values: list[str]) -> str:
    raw = json.dumps(values, ensure_ascii=False).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_roster_cursor(cursor: str) -> list[str]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        values: Any = json.loads(base64.urlsafe_b64decode(padded))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("the cursor is not one this API gave") from exc
    if not isinstance(values, list) or not all(
        isinstance(v, str) for v in cast("list[Any]", values)
    ):
        raise ValueError("the cursor is not one this API gave")
    return cast("list[str]", values)


class RosterParams(BaseModel):
    limit: int = Field(default=50, ge=1, le=MAX_ROSTER_LIMIT)
    cursor: str | None = Field(
        default=None, description="`next_cursor` of the previous answer, as given."
    )
    search: str | None = Field(
        default=None, max_length=100, description="A part of the name or of a role."
    )
    member_id: list[UUID] | None = Field(
        default=None,
        max_length=MAX_ROSTER_LIMIT,
        description="Only these members, in the collective's order.",
    )
    include_inactive: bool = True

    @field_validator("cursor")
    @classmethod
    def _cursor(cls, value: str | None) -> str | None:
        if value is not None:
            decode_roster_cursor(value)
        return value

    def to_dto(self) -> RosterQueryDTO:
        return RosterQueryDTO(
            limit=self.limit,
            cursor=None if self.cursor is None else decode_roster_cursor(self.cursor),
            search=self.search.strip() or None if self.search else None,
            member_ids=self.member_id,
            include_inactive=self.include_inactive,
        )


class JoinedMember(FromDTOMixinV1, BaseModel):
    id: UUID
    person: MemberPerson
    is_active: bool
    roles: list[RolePreview]
    joined_at: datetime.datetime = Field(
        description="The first joining, or the last return when the collective "
        "resets it."
    )


class RosterRow(FromDTOMixinV1, BaseModel):
    member: JoinedMember
    role_id: UUID | None = Field(
        description="The role the row stands under; a member with several roles "
        "has a row per role when the collective lists them under each."
    )


class JoinedRoster(BaseModel):
    """A page of the roster in the order the collective's settings describe."""

    collective_id: UUID
    rows: list[RosterRow]
    next_cursor: str | None

    @classmethod
    def from_dto(cls, dto: JoinedRosterDTO) -> "JoinedRoster":
        return cls(
            collective_id=dto.collective_id,
            rows=[RosterRow.from_dto(row) for row in dto.rows],
            next_cursor=None
            if dto.next_cursor is None
            else encode_roster_cursor(dto.next_cursor),
        )
