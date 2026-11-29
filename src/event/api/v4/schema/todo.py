from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from core.schema.v1.mixin.dto import FromDTOMixinV1
from event.api.v3.schema.todo import TodoItem


class TodoKindV4(StrEnum):
    ATTENDANCE = "attendance"
    CONSENT = "consent"
    FILL_FIELDS = "fill_fields"
    ONBOARDING = "onboarding"
    CHANNEL = "channel"


class ChannelTodo(FromDTOMixinV1, BaseModel):
    transport: str
    label: str
    family: str = Field(description="email, push or messenger.")
    state: str = Field(description="`broken`: the channel stopped accepting.")

    model_config = ConfigDict(from_attributes=True)


class TodoItemV4(TodoItem):
    kind: TodoKindV4  # pyright: ignore[reportIncompatibleVariableOverride]  # v4 adds kinds to the frozen v3 enum
    channel: ChannelTodo | None = Field(
        default=None,
        description="`channel` only: a channel of notifications that stopped working "
        "(the bot was blocked).",
    )


class TodoListV4(FromDTOMixinV1, BaseModel):
    items: list[TodoItemV4]
    unavailable: list[TodoKindV4] = Field(
        description="Kinds that could not be worked out now (a service did not "
        "answer); the client keeps what it showed for them."
    )

    model_config = ConfigDict(from_attributes=True)
