from fastapi import APIRouter

from core.dependencies.auth import UserJWTDep
from core.schema.error import auth_responses
from event.api.v4.schema.catalog import SettingsCatalog, StatusConditionInfo
from event.service.status_conditions import CONDITIONS

router = APIRouter(prefix="/settings-catalog", tags=["collective-settings"])


@router.get("", responses={**auth_responses()})
async def get_settings_catalog(user: UserJWTDep) -> SettingsCatalog:
    """What the settings can name, with the words to show: a new condition of a
    status rule appears here without a change of the client."""
    return SettingsCatalog(
        conditions=[
            StatusConditionInfo(key=key, label=spec.label)
            for key, spec in CONDITIONS.items()
        ]
    )
