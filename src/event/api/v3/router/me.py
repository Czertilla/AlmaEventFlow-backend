from fastapi import APIRouter

from core.dependencies.auth import UserJWTDep
from core.schema.error import auth_responses
from event.api.v3.docs import PERSON_INTAKE_ERRORS
from event.api.v3.schema.onboarding import PersonIntake, PersonIntakeWrite
from event.api.v3.schema.todo import TodoList
from event.dependency.onboarding import OnboardingUOWDep, TodoUOWDep
from event.dto.member_profile import ProfileViewerDTO
from event.service.onboarding import OnboardingService
from event.service.todo import TodoService

router = APIRouter(prefix="/me", tags=["me"])


@router.get("/todo", responses={**auth_responses()})
async def get_my_todo(user: UserJWTDep, uow: TodoUOWDep) -> TodoList:
    """Everything the caller has to do, in one answer: places on active events to
    mark, policies of their collectives to agree to (again, after coming back),
    fields those policies need. Each item has a stable `id` and a `kind`."""
    viewer = ProfileViewerDTO(person_id=user.person_id, is_superuser=user.is_superuser)
    return TodoList.from_dto(await TodoService(uow).todo(viewer))


@router.get("/intake", responses={**PERSON_INTAKE_ERRORS})
async def get_my_intake(user: UserJWTDep, uow: OnboardingUOWDep) -> PersonIntake:
    viewer = ProfileViewerDTO(person_id=user.person_id, is_superuser=user.is_superuser)
    return PersonIntake.from_dto(await OnboardingService(uow).my_intake(viewer))


@router.put("/intake", responses={**PERSON_INTAKE_ERRORS})
async def put_my_intake(
    body: PersonIntakeWrite, user: UserJWTDep, uow: OnboardingUOWDep
) -> PersonIntake:
    """Whether leaders may invite the caller; a leader who tries is not told why
    they cannot."""
    viewer = ProfileViewerDTO(person_id=user.person_id, is_superuser=user.is_superuser)
    return PersonIntake.from_dto(
        await OnboardingService(uow).my_intake(viewer, body.accepts_invites)
    )
