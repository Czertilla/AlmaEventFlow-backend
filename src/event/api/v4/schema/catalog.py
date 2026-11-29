from pydantic import BaseModel

from event.dto.collective_settings import StatusCondition


class StatusConditionInfo(BaseModel):
    key: StatusCondition
    label: str


class SettingsCatalog(BaseModel):
    conditions: list[StatusConditionInfo]
