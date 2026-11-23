import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from core.schema.v1.mixin.dto import FromDTOMixinV1, ToDTOMixinV1
from event.dto.onboarding import CollectiveDirectoryFilterDTO
from event.enum.onboarding import CollectiveRelation, DirectoryOrder


class CollectiveCard(FromDTOMixinV1, BaseModel):
    id: UUID
    name: str
    university_id: UUID | None
    university_name: str | None
    is_verified: bool
    principal_id: UUID | None = Field(
        description="The leader; their name and contacts come from profile, as far "
        "as they opened them."
    )
    member_count: int = Field(description="Active members.")
    relation: CollectiveRelation = Field(description="How the caller stands to it.")
    onboarding_id: UUID | None = Field(
        default=None, description="The caller's open onboarding with it."
    )
    can_request: bool = Field(
        default=False,
        description="Whether the caller may ask to join now; why not is not told "
        "beyond `relation` and `retry_after`.",
    )
    retry_after: datetime.datetime | None = Field(
        default=None,
        description="When the caller may ask again after a declined or withdrawn "
        "request.",
    )

    model_config = ConfigDict(from_attributes=True)


class CollectiveDirectoryFilter(ToDTOMixinV1, BaseModel):
    __dto_cls__ = CollectiveDirectoryFilterDTO

    search: str | None = Field(default=None, max_length=128)
    university_id: UUID | None = None
    is_verified: bool | None = None
    is_open: bool | None = None
    joined: bool | None = None
    order_by: DirectoryOrder = DirectoryOrder.NAME
