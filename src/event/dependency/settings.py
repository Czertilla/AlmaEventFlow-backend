from typing import Annotated

from fastapi import Depends

from event.uow.settings import AutomationUOW, CollectiveSettingsUOW

from ._uow import UOWDep

CollectiveSettingsUOWDep = Annotated[
    CollectiveSettingsUOW, Depends(UOWDep(CollectiveSettingsUOW))
]
AutomationUOWDep = Annotated[AutomationUOW, Depends(UOWDep(AutomationUOW))]
