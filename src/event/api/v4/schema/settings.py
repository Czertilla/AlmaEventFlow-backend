import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from core.schema.v1.mixin.dto import FromDTOMixinV1
from event.api.v1.schema.role import RolePreview
from event.api.v2.schema.member_profile import MemberPerson
from event.dto.collective_settings import (
    AutoStatus,
    RoleDuplicates,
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


class CollectiveSettingsPatch(BaseModel):
    """A part of the settings: what is left out stays as it is, a list replaces."""

    reminders: RemindersPatch | None = None
    status_rules: list[StatusRule] | None = Field(default=None, max_length=10)
    member_sort: MemberSortPatch | None = None

    def fragment(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_unset=True, exclude_none=True)


class JoinedMember(FromDTOMixinV1, BaseModel):
    id: UUID
    person: MemberPerson
    is_active: bool
    roles: list[RolePreview]
    joined_at: datetime.datetime = Field(
        description="When the membership became active last."
    )


class JoinedRoster(FromDTOMixinV1, BaseModel):
    collective_id: UUID
    members: list[JoinedMember]
