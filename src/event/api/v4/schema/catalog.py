from pydantic import BaseModel, Field

from event.api.v4.schema.settings import CollectiveSettings
from event.dto.collective_settings import StatusCondition


class StatusConditionInfo(BaseModel):
    key: StatusCondition
    label: str


class SettingsCatalog(BaseModel):
    conditions: list[StatusConditionInfo]
    defaults: CollectiveSettings = Field(
        description="The settings of a collective that has changed nothing."
    )
