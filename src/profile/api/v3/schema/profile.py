import datetime
from profile.api.v2.schema.profile import MyProfileRead, MyProfileWrite
from profile.dto.my_profile import MyNameVariantDTO, MyPassportDTO, MyProfileWriteDTO
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.schema.v1.mixin.dto import FromDTOMixinV1, ToDTOMixinV1

MAX_PASSPORTS = 5


class MyNameVariantData(BaseModel, ToDTOMixinV1):
    __dto_cls__ = MyNameVariantDTO

    surname: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=128)
    patronymic: str | None = Field(default=None, max_length=128)

    model_config = ConfigDict(str_strip_whitespace=True)


class MyPassportData(BaseModel, ToDTOMixinV1):
    __dto_cls__ = MyPassportDTO

    id: UUID | None = Field(
        default=None,
        description="Keeps and changes an existing passport; one left out is deleted.",
    )
    number: str = Field(min_length=1, max_length=32)
    expire_date: datetime.date | None = None
    is_foreign: bool = False
    issued_date: datetime.date | None = None
    issued_authority: str | None = Field(default=None, max_length=512)
    name_variant: MyNameVariantData | None = Field(
        default=None, description="The name as the passport spells it, when it differs."
    )

    model_config = ConfigDict(str_strip_whitespace=True)


class MyProfileWriteV3(MyProfileWrite):
    __dto_cls__ = MyProfileWriteDTO

    passports: list[MyPassportData] = Field(
        default_factory=list, max_length=MAX_PASSPORTS
    )


class MyNameVariantRead(FromDTOMixinV1, BaseModel):
    surname: str
    name: str
    patronymic: str | None

    model_config = ConfigDict(from_attributes=True)


class MyPassportRead(FromDTOMixinV1, BaseModel):
    id: UUID
    number: str
    expire_date: datetime.date | None
    is_foreign: bool
    issued_date: datetime.date | None
    issued_authority: str | None
    name_variant: MyNameVariantRead | None
    created_at: datetime.datetime
    edited_at: datetime.datetime | None

    model_config = ConfigDict(from_attributes=True)


class MyProfileReadV3(MyProfileRead):
    passports: list[MyPassportRead] = Field(
        default_factory=list,
        description="Read through the journal of sensitive data, as the owner.",
    )

    @field_validator("passports", mode="before")
    @classmethod
    def _none_is_empty(cls, value: object) -> object:
        return [] if value is None else value


class AbsentFields(BaseModel):
    keys: list[str] = Field(
        max_length=32,
        description="Optional registry fields the person has no value for "
        "(not a student, no Telegram); a policy stops asking for them.",
    )
