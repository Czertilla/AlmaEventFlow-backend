from datetime import datetime
from uuid import UUID

from pydantic import Field

from core.schema.message.core import MQRequest


class MyCollectivesRequest(MQRequest):
    person_id: UUID


class MyCollectiveData(MQRequest):
    id: UUID
    name: str
    principal_id: UUID
    is_verified: bool


class MyCollectivesResponse(MQRequest):
    collectives: list[MyCollectiveData]


class SharedCollectiveSubjectsRequest(MQRequest):
    viewer_person_id: UUID
    subject_ids: list[UUID] | None = None


class SharedCollectiveSubjectsResponse(MQRequest):
    person_ids: list[UUID]


class CollectivePrincipalCheckRequest(MQRequest):
    person_id: UUID
    collective_id: UUID


class CollectivePrincipalCheckResponse(MQRequest):
    is_principal: bool
    name: str | None = None
    is_verified: bool = False


class CollectiveActiveMembersRequest(MQRequest):
    collective_id: UUID


class ActiveMemberData(MQRequest):
    person_id: UUID
    activated_at: datetime = Field(
        description="When the membership became active last: made, or returned to."
    )


class CollectiveActiveMembersResponse(MQRequest):
    person_ids: list[UUID]
    members: list[ActiveMemberData] = Field(default_factory=list)


class MyAttendanceRequest(MQRequest):
    person_id: UUID
    event_id: UUID


class AttendanceData(MQRequest):
    id: UUID
    member_id: UUID
    participation_id: UUID
    is_attended: bool
    is_verified: bool | None
    comment: str | None
    created_at: datetime
    edited_at: datetime | None


class MyAttendanceResponse(MQRequest):
    attendances: list[AttendanceData]


class PatchMyAttendanceRequest(MQRequest):
    person_id: UUID
    member_id: UUID
    attendance_id: UUID
    is_attended: bool
