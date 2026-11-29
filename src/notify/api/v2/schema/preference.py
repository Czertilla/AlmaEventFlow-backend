from pydantic import BaseModel, Field

from core.enum.notify import ChannelFamily, ChannelState, TransportTypeEnum
from core.schema.v1.mixin.dto import FromDTOMixinV1, ToDTOMixinV1
from notify.api.v1.schema.preference import PreferenceItem
from notify.dto.preference import CellDTO, PreferenceMatrixPatchDTO


class NotificationTypeRead(FromDTOMixinV1, BaseModel):
    key: str
    label: str
    group: str
    channels: list[PreferenceItem]
    essential: bool = Field(
        description="Security notices: one connected channel always stays on."
    )


class NotificationChannelRead(FromDTOMixinV1, BaseModel):
    transport: TransportTypeEnum
    label: str
    family: ChannelFamily = Field(
        description="email, push to the devices, or a messenger reached via the bot."
    )
    is_available: bool = Field(description="The server can deliver through it.")
    state: ChannelState = Field(
        description="connected; not_connected (no address or device); broken (the "
        "only devices stopped accepting, e.g. the bot was blocked)."
    )


class PreferenceMatrixRead(FromDTOMixinV1, BaseModel):
    types: list[NotificationTypeRead]
    channels: list[NotificationChannelRead]
    fallback_email: bool = Field(
        description="Send by email when no enabled channel can deliver."
    )


class PreferenceCellPatch(BaseModel, ToDTOMixinV1):
    __dto_cls__ = CellDTO

    type: str = Field(max_length=64)
    transport: TransportTypeEnum
    is_enabled: bool


class PreferenceMatrixPatch(BaseModel, ToDTOMixinV1):
    __dto_cls__ = PreferenceMatrixPatchDTO

    cells: list[PreferenceCellPatch] = Field(default_factory=list, max_length=500)
    fallback_email: bool | None = None
