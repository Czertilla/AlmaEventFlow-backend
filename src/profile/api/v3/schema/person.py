from profile.enum.contact import ContactType

from pydantic import BaseModel, ConfigDict

from core.schema.v1.mixin.dto import FromDTOMixinV1


class VisibleContactRead(FromDTOMixinV1, BaseModel):
    type: ContactType
    value: str
    is_main: bool

    model_config = ConfigDict(from_attributes=True)
