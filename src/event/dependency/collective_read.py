from typing import Annotated

from fastapi import Depends

from event.uow.collective_read import CollectiveReadUOW

from ._uow import UOWDep

CollectiveReadUOWDep = Annotated[
    CollectiveReadUOW, Depends(UOWDep(CollectiveReadUOW))
]
