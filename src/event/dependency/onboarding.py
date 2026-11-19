from typing import Annotated

from fastapi import Depends

from event.uow.onboarding import OnboardingUOW, TodoUOW

from ._uow import UOWDep

OnboardingUOWDep = Annotated[OnboardingUOW, Depends(UOWDep(OnboardingUOW))]
TodoUOWDep = Annotated[TodoUOW, Depends(UOWDep(TodoUOW))]
