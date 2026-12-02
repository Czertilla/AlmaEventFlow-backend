import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from core.schema.v1.mixin.dto import FromDTOMixinV1
from event.api.v4.schema.settings import CollectiveSettingsPatch
from event.dto.collective_settings import PresetPatchDTO, PresetWriteDTO


class PresetSection(StrEnum):
    REMINDERS = "reminders"
    STATUS_RULES = "status_rules"
    MEMBER_SORT = "member_sort"


class PresetRead(FromDTOMixinV1, BaseModel):
    id: UUID
    title: str
    description: str | None
    data: CollectiveSettingsPatch
    author_label: str | None = Field(description="The signature its author chose.")
    author_person_id: UUID | None = Field(
        default=None,
        description="The author; their name is shown as far as its audience allows "
        "(`POST /profile/v2/persons/names`).",
    )
    is_official: bool = Field(description="Published by the administration.")
    is_mine: bool
    created_at: datetime.datetime
    edited_at: datetime.datetime | None


class PresetCreate(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    author_label: str | None = Field(default=None, max_length=80)
    data: CollectiveSettingsPatch

    def to_dto(self) -> PresetWriteDTO:
        return PresetWriteDTO(
            title=self.title,
            description=self.description,
            author_label=self.author_label,
            data=self.data.fragment(),
        )


class PresetPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    author_label: str | None = Field(default=None, max_length=80)
    data: CollectiveSettingsPatch | None = None
    is_official: bool | None = Field(
        default=None, description="Superusers only: mark or unmark it as official."
    )

    def to_dto(self) -> PresetPatchDTO:
        data: dict[str, Any] | None = self.data.fragment() if self.data else None
        return PresetPatchDTO(
            title=self.title,
            description=self.description,
            author_label=self.author_label,
            data=data,
            is_official=self.is_official,
            fields_set=frozenset(self.model_fields_set),
        )
