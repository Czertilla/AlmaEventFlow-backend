from datetime import datetime
from profile.api.v2.schema.access_log import AccessFieldRead
from profile.dto.consent import ConsentCreateDTO, PolicyCreateDTO
from profile.enum.consent import ConsentState
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from core.schema.v1.mixin.dto import FromDTOMixinV1, ToDTOMixinV1


class PolicyCreate(BaseModel, ToDTOMixinV1):
    __dto_cls__ = PolicyCreateDTO

    fields: list[str] = Field(
        min_length=1,
        max_length=64,
        description="Keys of grantable fields "
        "(`GET /profile/v2/access-requests/fields`).",
    )
    purpose: str = Field(
        max_length=4000,
        description="Why the leader processes the data. Its length after trimming is "
        "bounded by the server settings.",
    )
    comment: str | None = Field(default=None, max_length=4000)


class CollectivePolicyRead(FromDTOMixinV1, BaseModel):
    id: UUID
    collective_id: UUID
    collective_name: str
    version: int
    purpose: str
    comment: str | None
    text: str = Field(description="The text a member agrees to, kept with the version.")
    text_hash: str = Field(description="SHA-256 of `text`, hex.")
    fields: list[AccessFieldRead]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ConsentCreate(BaseModel, ToDTOMixinV1):
    __dto_cls__ = ConsentCreateDTO

    policy_id: UUID = Field(description="The latest version of the policy.")
    text_hash: str = Field(
        min_length=64,
        max_length=64,
        description="SHA-256 of the text shown to the member, hex.",
    )


class ConsentStateRead(FromDTOMixinV1, BaseModel):
    collective_id: UUID
    policy: CollectivePolicyRead | None = Field(description="The latest version.")
    state: ConsentState
    consented_versions: list[int] = Field(
        description="Versions the member's consent is valid for now."
    )
    given_at: datetime | None
    empty_fields: list[AccessFieldRead] = Field(
        description="Fields of the latest version the member has no value for yet."
    )

    model_config = ConfigDict(from_attributes=True)


class MyConsentRead(FromDTOMixinV1, BaseModel):
    collective_id: UUID
    collective_name: str
    version: int | None = Field(description="The version of the last consent.")
    given_at: datetime | None
    revoked_at: datetime | None
    is_revoked: bool

    model_config = ConfigDict(from_attributes=True)


class MemberFieldRead(FromDTOMixinV1, BaseModel):
    key: str
    label: str
    available: bool = Field(description="A valid consent of the member covers it.")

    model_config = ConfigDict(from_attributes=True)


class MemberDataRead(FromDTOMixinV1, BaseModel):
    collective_id: UUID
    person_id: UUID
    state: ConsentState
    consented_versions: list[int]
    fields: list[MemberFieldRead] = Field(
        description="Every field of every version of the policy, without values."
    )

    model_config = ConfigDict(from_attributes=True)


class RevealedFieldRead(FromDTOMixinV1, BaseModel):
    key: str
    label: str
    values: list[Any] = Field(
        description="One value per stored row (each contact, each passport); a field "
        "of several columns as an object of them."
    )
    policy_version: int = Field(description="The version whose consent opened it.")

    model_config = ConfigDict(from_attributes=True)


class ConsentSubjectRead(FromDTOMixinV1, BaseModel):
    person_id: UUID
    records: list[dict[str, Any]] = Field(
        description="One record per stored row, only of the fields the consent covers."
    )
    reason: ConsentState | None = Field(
        description="Why some fields are empty: `consent_missing` or "
        "`consent_outdated`."
    )
    missing_fields: list[str]

    model_config = ConfigDict(from_attributes=True)


class PolicyExportRead(FromDTOMixinV1, BaseModel):
    policy_id: UUID
    version: int
    exported_at: datetime
    fields: list[AccessFieldRead] = Field(description="The latest version's fields.")
    subjects: list[ConsentSubjectRead] = Field(
        description="Every active member but the leader, with or without data."
    )

    model_config = ConfigDict(from_attributes=True)
