from fastapi import APIRouter

from core.dependencies.auth import UserJWTDep
from core.schema.error import auth_responses
from event.api.v4.schema.todo import TodoListV4
from event.dependency.onboarding import TodoUOWDep
from event.dto.member_profile import ProfileViewerDTO
from event.service.todo import TodoService

router = APIRouter(prefix="/me", tags=["me"])


@router.get("/todo", responses={**auth_responses()})
async def get_my_todo(user: UserJWTDep, uow: TodoUOWDep) -> TodoListV4:
    """The checklist of v3 plus `channel`: a channel of notifications that stopped
    working for the caller, asked of notify each time."""
    viewer = ProfileViewerDTO(person_id=user.person_id, is_superuser=user.is_superuser)
    return TodoListV4.from_dto(await TodoService(uow).todo(viewer, user.id))
