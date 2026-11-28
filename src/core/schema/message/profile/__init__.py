from datetime import datetime
from uuid import UUID

from pydantic import Field

from core.enum.profile import ConsentState, PersonLinkSource
from core.schema.message.core import MQEvent, MQRequest


class PersonData(MQRequest):
    id: UUID
    surname: str = Field(max_length=128)
    name: str = Field(max_length=128)
    patronymic: str | None = Field(max_length=128)


class PersonCreatedEvent(MQEvent[PersonData]): ...


class PersonUpdatedEvent(PersonCreatedEvent): ...


class PersonLinkData(MQRequest):
    user_id: UUID
    person_id: UUID | None = Field(
        description="The person the account stands for now, none when it has no one."
    )


class PersonLinkChangedEvent(MQEvent[PersonLinkData]): ...


class LinkAccountRequest(MQRequest):
    user_id: UUID
    person_id: UUID
    replace: bool = False
    source: PersonLinkSource
    actor_id: UUID | None = Field(
        default=None,
        description="The account that asked for the link, none for the system.",
    )


class PersonDelete(MQRequest):
    id: UUID


class PersonDeletedEvent(MQEvent[PersonDelete]): ...


class MembershipData(MQRequest):
    collective_id: UUID
    activated_at: datetime


class ConsentTodoRequest(MQRequest):
    person_id: UUID
    memberships: list[MembershipData]


class PolicyFieldData(MQRequest):
    key: str
    label: str
    optional: bool = False


class ConsentTodoData(MQRequest):
    collective_id: UUID
    collective_name: str
    policy_id: UUID
    version: int
    comment: str | None = None
    text: str
    text_hash: str
    fields: list[PolicyFieldData]
    state: ConsentState
    missing_fields: list[PolicyFieldData] = Field(
        default_factory=list,
        description="Fields of the latest version the person agreed to and left empty.",
    )


class ConsentTodoResponse(MQRequest):
    items: list[ConsentTodoData]


class CollectiveMemberData(MQRequest):
    person_id: UUID
    activated_at: datetime


class CollectivePendingRequest(MQRequest):
    collective_id: UUID
    members: list[CollectiveMemberData] = Field(max_length=2000)


class PendingPersonData(MQRequest):
    person_id: UUID
    needs_consent: bool
    missing_fields: int


class CollectivePendingResponse(MQRequest):
    has_policy: bool
    items: list[PendingPersonData]
    """Only the members who owe something."""


class PersonAccountsRequest(MQRequest):
    person_ids: list[UUID] = Field(max_length=500)


class PersonAccountsResponse(MQRequest):
    person_ids: list[UUID]
    """The asked persons that have an account linked."""


class OnboardingConsentRequest(MQRequest):
    collective_id: UUID
    person_id: UUID
    user_id: UUID = Field(description="The account that agreed.")
    user_agent: str | None = Field(default=None, max_length=512)
    agreed_at: datetime = Field(
        description="When the candidate agreed: the version in force then is recorded."
    )
    activated_at: datetime = Field(description="When the membership became active.")


class OnboardingConsentResponse(MQRequest):
    policy_id: UUID | None = Field(
        description="The version recorded or already in force; none when there is "
        "nothing to record."
    )
