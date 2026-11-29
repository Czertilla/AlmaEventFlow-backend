from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.schema.v1.mixin.dto import FromDTOMixinV1
from event.api.v1.schema.stage import StageRead
from event.api.v2.schema.attendance import AttendanceReadV2
from event.api.v2.schema.event_page import PageEvent
from event.api.v4.schema.settings import JoinedMember
from event.api.v5.schema.roster import MemberPageParams, encoded
from event.dto.roster import MemberPageQueryDTO
from event.enum.priority import EventPriorityEnumV1


class ParticipationSummary(FromDTOMixinV1, BaseModel):
    id: UUID
    collective_id: UUID
    collective_name: str
    priority_degree: EventPriorityEnumV1 | None
    is_principal: bool = Field(
        description="The caller leads the collective (or is a superuser)."
    )
    is_member: bool = Field(
        description="The caller has a membership in the collective."
    )
    can_view_attendances: bool = Field(
        description="Only the leader and the members see the places."
    )
    attended_count: int | None = Field(
        description="Null unless the places are visible."
    )
    total_count: int | None
    unmarked_count: int | None
    unverified_count: int | None
    my_attendance: AttendanceReadV2 | None = Field(
        description="The caller's own place, if they have one."
    )

    model_config = ConfigDict(from_attributes=True)


class EventPageSummary(FromDTOMixinV1, BaseModel):
    """The page of an event without its places: those come page by page
    (`/participations/{id}/attendances`). Collectives are the participating ones,
    the caller's own first, then by name."""

    event: PageEvent
    stages: list[StageRead] = Field(description="By start.")
    participations: list[ParticipationSummary]
    editable_collective_id: UUID | None = Field(
        description="The collective the caller edits the event on behalf of, if any."
    )

    model_config = ConfigDict(from_attributes=True)


class PlacesParams(MemberPageParams):
    def to_dto(self) -> MemberPageQueryDTO:
        return self.members_dto()


class PlaceRow(FromDTOMixinV1, BaseModel):
    member: JoinedMember
    role_id: UUID | None = Field(
        description="The role the row stands under, as in the roster."
    )
    attendance: AttendanceReadV2

    model_config = ConfigDict(from_attributes=True)


class PlacesPage(FromDTOMixinV1, BaseModel):
    """A page of the places of a participation, in the order of the roster."""

    participation_id: UUID
    collective_id: UUID
    rows: list[PlaceRow]
    next_cursor: str | None

    model_config = ConfigDict(from_attributes=True)

    @field_validator("next_cursor", mode="before")
    @classmethod
    def _encode(cls, value: Any) -> Any:
        return encoded(value)
